"""Delivery: a task's pull request from ready to merged, what it shows and the accept command."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import types
import time
import unittest
import unittest.mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
from task_kit import Store, unmarked


class AcceptWhenHcCantStart(unittest.TestCase):
    """#1057: Accept ended in a traceback at its first hc call (busy_again(t, [detail(k) for k in live_agents(...)])) when
    hc couldn't be started. A real shepherdr-task accept on a throwaway store, its hc one the system can't run."""

    def test_a_plain_refusal_never_a_traceback(self):
        tmp = tempfile.mkdtemp()
        store, repo, fakebin = (os.path.join(tmp, n) for n in ("store", "repo", "bin"))
        os.makedirs(fakebin)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        hc = os.path.join(fakebin, "hc")
        with open(hc, "w") as f:
            f.write('#!/bin/sh\necho \'{"terminals": []}\'\n')
        os.chmod(hc, 0o755)
        # on this run's throwaway HOME shepherdr-task refuses hc (base.not_real): this hc is a fake, so let it
        b = ("import sys, runpy; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
             "import shepherdr_task.base as base; base.not_real = lambda: None;"
             "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        env = {**os.environ, "SHEPHERDR_TASK_STORE": store, "PATH": fakebin + os.pathsep + "/usr/bin:/bin"}
        ht = lambda *a: subprocess.run([sys.executable, "-c", b, BIN, os.path.join(BIN, "shepherdr-task"), *a, "--folder", repo],
                                       capture_output=True, text=True, env=env, cwd=repo)
        self.assertEqual(ht("add", "Try accept", "--here").returncode, 0)
        [path] = [os.path.join(store, f) for f in os.listdir(store) if f.endswith(".json")]
        with open(path) as f:
            d = json.load(f)
        d["tasks"][0].update(state="ready", ready_at=1, ready_turns={})
        with open(path, "w") as f:
            json.dump(d, f)
        with open(hc, "w") as f:
            f.write("echo no first line, so the system can't start it\n")  # Exec format error
        p = ht("accept", "1")
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, 1)
        self.assertIn("shepherdr-task: couldn't start hc", p.stderr)
        with open(path) as f:
            self.assertEqual(json.load(f)["tasks"][0]["state"], "ready")


class WorkOnARenamedBranch(unittest.TestCase):
    """dmalis/shepherdr#401: a task's pull request squash-merged and GitHub deleted its branch; its agent committed more,
    renamed the branch and opened a second pull request from it. `ready --pr <n>` never takes that one for the merged
    task, and says how to hand it in as a task of its own (add --pr, then start), in a space with no Assistant; ready
    itself leaves the checkout, refs and pull requests as they are. The commands it says are run as said: the new task
    starts at the second pull request's head and hands that one in, no third one opened. The real shepherdr-task on a
    throwaway Shepherdr (test/harness.py), its fake GitHub and hc."""

    def setUp(self):
        import harness
        # Merge: Ask the developer first, the default these were written under (dmalis/shepherdr#882: now Your Assistant decides)
        self.th = harness.Throwaway(name="pr", settings={"tasks": {"merge": "ask"}})
        self.addCleanup(self.th.close)
        self.repo = self.th.repo("prrename", github=True)
        v = self.ok("add", "Fix the login", "--space", "sp1", "--prompt", "Make the login say fixed.", "--json")
        self.key = v["ref"]
        self.ok("start", self.key)
        t = self.task()
        self.wt, self.branch = t["worktree"], t["branch"]
        self.worker = t["agents"][-1]["address"]
        self.commit("login.txt", "login: fixed\n", "Fix the login")
        self.ok("ready", self.key, "--summary", "The login says fixed", cwd=self.wt, terminal=self.worker)
        self.assertEqual(self.task()["pr"]["number"], 1)
        self.squash_merge(1)

    # ---- the world ---------------------------------------------------------------------------------------------------

    def ht(self, *args, cwd=None, terminal=None):
        return self.th.ht(*args, cwd=cwd or self.repo, terminal=terminal)

    def ok(self, *args, cwd=None, terminal=None):
        r = self.ht(*args, cwd=cwd, terminal=terminal)
        self.assertEqual(r["code"], 0, r["err"] + r["out"])
        return json.loads(r["out"]) if "--json" in args else r["out"]

    def git(self, cwd, *args):
        r = subprocess.run(["git", *args], cwd=cwd, env=self.th.env(), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, name, text, subject, cwd=None):
        with open(os.path.join(cwd or self.wt, name), "w") as f:
            f.write(text)
        self.git(cwd or self.wt, "add", name)
        self.git(cwd or self.wt, "commit", "-q", "-m", subject)
        return self.git(cwd or self.wt, "rev-parse", "HEAD")

    def task(self, key=None):
        return next(t for t in self.th.tasks() if f"-{t['id']}" == "-" + (key or self.key).rsplit("-", 1)[1])

    def gh_state(self):
        with open(os.path.join(self.th.hcdir, "gh.json")) as f:
            return json.load(f)

    def squash_merge(self, n):
        """Pull request #n squash-merged on GitHub (one new commit on main, its tree), its branch deleted there."""
        d = self.gh_state()
        pr = next(p for p in d["prs"] if p["number"] == n)
        remote = self.th.gh_remote
        tree = self.git(self.repo, "rev-parse", f"{pr['sha']}^{{tree}}")
        main = self.git(self.repo, "--git-dir", remote, "rev-parse", "refs/heads/main")
        squash = self.git(self.repo, "--git-dir", remote, "commit-tree", tree, "-p", main, "-m", f"{pr['title']} (#{n})")
        self.git(self.repo, "--git-dir", remote, "update-ref", "refs/heads/main", squash)
        self.git(self.repo, "--git-dir", remote, "update-ref", "-d", f"refs/heads/{pr['head']}")
        pr["state"], pr["merged"] = "MERGED", squash
        with open(os.path.join(self.th.hcdir, "gh.json"), "w") as f:
            json.dump(d, f)

    def more_work(self):
        return self.commit("retry.txt", "retry keeps the login\n", "Retry keeps the login")

    def done_after(self, change):
        """change() after the merge, then the scheduler's round: Done, merged, its worktree kept for what change made."""
        change()
        self.ok("tick")
        t = self.task()
        self.assertEqual((t["state"], t.get("merged"), os.path.isdir(self.wt)), ("done", True, True))

    def open_pr(self, head, title, base="main"):
        """A pull request opened by hand (as the agent did), on the fake GitHub: its number."""
        r = subprocess.run(["gh", "pr", "create", "--repo", "flow/shop", "--head", head, "--base", base, "--title", title,
                            "--body", "By hand"], env=self.th.env(), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return int(r.stdout.strip().rsplit("/", 1)[1])

    def renamed_with_a_second_pr(self, more=True, base="main"):
        """More work after the merge, the branch renamed, pushed and opened as pull request #2 into base (by hand, as
        the agent did)."""
        if more:
            self.more_work()
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.git(self.wt, "push", "-q", "origin", "login-part-2")
        self.assertEqual(self.open_pr("login-part-2", "Retry keeps the login", base=base), 2)
        return self.git(self.wt, "rev-parse", "HEAD")

    def set_task(self, **fields):
        """The first task's record changed in its list (as an older add would have left it)."""
        [name] = [n for n in os.listdir(self.th.store) if n.endswith(".json") and not n.startswith(".")]
        path = os.path.join(self.th.store, name)
        with open(path) as f:
            d = json.load(f)
        next(t for t in d["tasks"] if t["id"] == self.task()["id"]).update(fields)
        with open(path, "w") as f:
            json.dump(d, f)

    def refs(self):
        return {"local": self.git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"),
                "checkout": self.git(self.wt, "symbolic-ref", "--short", "HEAD"), "head": self.git(self.wt, "rev-parse", "HEAD"),
                "prs": [(p["number"], p["state"], p["head"]) for p in self.gh_state()["prs"]],
                "pr": {k: self.task()["pr"].get(k) for k in ("number", "url", "taken", "branch")},
                "state": self.task()["state"]}

    def said(self, *more):
        r = self.ht("ready", self.key, "--summary", "Retry keeps the login", *more, cwd=self.wt, terminal=self.worker)
        self.assertNotEqual(r["code"], 0, r["out"])
        return " ".join((r["err"] + r["out"]).split())

    def commands(self, words):
        """The backquoted shepherdr-task commands ready said, as argv (its own path first)."""
        return [shlex.split(c.replace("<its key>", "KEY")) for c in re.findall(r"`([^`]*shepherdr-task[^`]*)`", words)]

    # ---- the cases ---------------------------------------------------------------------------------------------------

    def hand_in_as_said(self, words, head):
        """Runs the add and start ready said, as said; the new task starts at #2's head and hands it in."""
        add, start = [c for c in self.commands(words) if c[1] in ("add", "start")]
        self.assertEqual((add[1], add[-2:]), ("add", ["--", "Retry keeps the login"]))
        self.assertEqual((add[add.index("--pr") + 1], add[add.index("--folder") + 1], add[add.index("--space") + 1]),
                         ("2", self.repo, "sp1"))
        self.assertEqual(start[1:5], ["start", "KEY", "--folder", self.repo])
        out = self.ok(*add[1:])
        new = re.search(r"its key, for commands only: ([A-Z]+-\d+)", out).group(1)
        self.ok(*[new if a == "KEY" else a for a in start[1:]])
        n = self.task(new)
        self.assertEqual(self.git(n["worktree"], "rev-parse", "HEAD"), head, "starts at #2's head on GitHub")
        self.assertEqual((n["pr"]["number"], n["pr"]["taken"], n["pr"]["branch"]), (2, True, "login-part-2"))
        before = len(self.gh_state()["prs"])
        self.ok("ready", new, "--summary", "Retry keeps the login", cwd=n["worktree"], terminal=n["agents"][-1]["address"])
        self.assertEqual(len(self.gh_state()["prs"]), before, "no other pull request opened")
        n = self.task(new)
        self.assertEqual((n["state"], n["pr"]["number"]), ("ready", 2))

    def test_ready_pr_before_the_task_is_done_says_how_to_hand_it_in(self):
        head = self.renamed_with_a_second_pr()
        before = self.refs()
        words = self.said("--pr", "2")
        self.assertNotIn("Assistant for", words)
        self.assertIn("HEAD is on login-part-2, not on this task's branch", words)
        self.assertIn("Pull request #2 (login-part-2) goes in as a task of its own that takes it, no Assistant needed", words)
        self.assertNotIn(f"git switch {self.branch}", words)
        self.assertNotIn("This checkout has", words, "everything it has is on #2")
        self.assertEqual(self.refs(), before, "ready moved nothing")
        self.hand_in_as_said(words, head)
        self.assertEqual(self.task()["pr"]["number"], 1, "the first task keeps its own pull request")

    def test_ready_pr_on_a_done_task_says_how_to_hand_it_in(self):
        self.done_after(self.more_work)
        head = self.renamed_with_a_second_pr(more=False)
        # one more commit only this checkout has: named, with the push that takes it to #2 first
        only = self.commit("retry.txt", "retry keeps the login, twice\n", "Retry twice")
        before = self.refs()
        words = self.said("--pr", "#2")
        self.assertIn("Pull request #1 already merged, so \"Fix the login\" is done and stays done: ready never takes "
                      "another pull request for it. Pull request #2 (login-part-2) goes in as a task of its own", words)
        self.assertIn("This checkout has 1 commit #2 doesn't (\"Retry twice\"): push it first (`git push origin "
                      "HEAD:login-part-2`", words)
        self.assertEqual(self.refs(), before, "ready moved nothing")
        self.git(self.wt, "push", "-q", "origin", "HEAD:login-part-2")
        self.assertNotIn("This checkout has", self.said("--pr", "2"))
        self.hand_in_as_said(words, only)
        self.assertNotEqual(head, only)
        t = self.task()
        self.assertEqual((t["state"], t["pr"]["number"], t.get("merged")), ("done", 1, True), "its merge and history kept")

    def test_another_branchs_pull_request_is_never_pushed_to(self):
        """Review round 1: the checkout on login-part-2, ready --pr names #3, from another branch: its commits are
        carried by cherry-pick in the new task, never pushed onto #3's branch."""
        self.renamed_with_a_second_pr()
        retry = self.git(self.wt, "rev-parse", "HEAD")
        other = self.th.repo("prother")
        self.git(other, "remote", "add", "origin", "https://github.com/flow/shop.git")
        self.git(other, "config", f"url.{self.th.gh_remote}.insteadOf", "https://github.com/flow/shop.git")
        self.git(other, "fetch", "-q", "origin", "main")
        self.git(other, "switch", "-q", "-c", "other-fix", "FETCH_HEAD")
        self.commit("other.txt", "another fix\n", "Another fix", cwd=other)
        self.git(other, "push", "-q", "origin", "other-fix")
        self.assertEqual(self.open_pr("other-fix", "Another fix"), 3)
        # #3's head not fetched here: nothing to push, the commits go over in the new task
        words = self.said("--pr", "3")
        self.assertNotIn("git push", words)
        self.assertIn("#3's head on GitHub isn't known here: any commit only this checkout has goes over in the new task",
                      words)
        self.git(self.wt, "fetch", "-q", "origin", "other-fix")
        words = self.said("--pr", "3")
        self.assertNotIn("git push", words)
        self.assertIn(f"This checkout has 1 commit #3 doesn't (\"Retry keeps the login\"), and #3's branch other-fix isn't "
                      f"this checkout's to push to: carry it over in the new task, in its worktree once it starts "
                      f"(`git cherry-pick {retry}`)", words)

    def test_a_done_tasks_checkout_is_checked_first(self):
        """Review round 1: on a Done task too, uncommitted work and a detached HEAD away from its branch's tip are
        refused before any words on handing it in, and a branch that's gone is never one to switch to."""
        self.done_after(self.more_work)
        self.renamed_with_a_second_pr(more=False)
        with open(os.path.join(self.wt, "retry.txt"), "a") as f:
            f.write("not committed\n")
        for more in (("--pr", "2"), ()):
            words = self.said(*more)
            self.assertIn("has uncommitted changes. Commit them, then run ready again.", words)
            self.assertNotIn(" add ", words)
        self.git(self.wt, "checkout", "-q", "--", "retry.txt")
        self.git(self.wt, "switch", "-q", "--detach", "HEAD~1")
        for more in (("--pr", "2"), ()):
            words = self.said(*more)
            self.assertIn(f"HEAD is on a detached commit", words)
            self.assertIn(f"{self.branch} is gone here, so put HEAD on a branch of its own", words)
            self.assertNotIn(f"git switch {self.branch}", words)
            self.assertNotIn("Assistant", words)
            self.assertNotIn(" add ", words)

    def test_a_done_task_whose_branch_was_renamed_never_says_nothing_came_after(self):
        self.done_after(self.more_work)
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        words = self.said()
        self.assertNotIn("Nothing on", words)
        self.assertIn(f"This checkout (login-part-2; its branch {self.branch} is gone here) has 1 change since that main "
                      "doesn't have (\"Retry keeps the login\")", words)
        self.assertIn("run ready again with --pr <its number>", words)
        self.assertEqual(self.task().get("after_merge"), None, "its record still reads its branch only")
        # the name given back as said, then the follow-up it names carries the commit
        cmds = re.findall(r"`([^`]*)`", words)
        back = shlex.split(next(c for c in cmds if " branch -m " in c))
        self.assertEqual(back, ["git", "-C", self.wt, "branch", "-m", self.branch])
        self.git(self.wt, *back[3:])
        follow = [c for c in self.commands(words) if c[1] == "follow-up"]
        self.assertEqual(len(follow), 1, words)
        self.ok(*follow[0][1:])
        self.assertEqual(self.task()["after_merge"]["follow_up"]["title"], "Retry keeps the login")
        self.assertIn("Its follow-up task Retry keeps the login carries its later commits", self.said())

    def test_a_follow_up_already_recorded_stays_after_a_rename(self):
        """Review round 1: a follow-up started before the rename still carries them, and none other is offered."""
        self.done_after(self.more_work)
        self.ok("follow-up", self.key)
        had = self.task()["after_merge"]
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        words = self.said()
        self.assertIn("Its follow-up task Retry keeps the login carries its later commits. End your turn.", words)
        self.assertNotIn("follow-up " + self.key, words)
        self.assertEqual(self.task()["after_merge"]["follow_up"], had["follow_up"])
        # review round 2: detached at the merged commit, ready refuses, and neither it nor the scheduler drops the record
        self.git(self.wt, "switch", "-q", "--detach", "HEAD~1")
        self.assertIn("HEAD is on a detached commit", self.said())
        self.set_task(after_merge_looked=0)
        self.ok("tick")
        self.assertEqual(self.task()["after_merge"]["follow_up"], had["follow_up"])
        self.git(self.wt, "switch", "-q", "login-part-2")
        self.assertIn("Its follow-up task Retry keeps the login carries its later commits", self.said())
        self.assertEqual(sum(1 for t in self.th.tasks() if t.get("title") == "Retry keeps the login"), 1,
                         "no second follow-up")

    def test_merge_edits_on_a_renamed_checkout_are_never_nothing(self):
        """Review round 1: a merge commit after the merge whose own edits main doesn't have (a conflict resolved, say)
        is kept and said, with how to hand it in."""
        def merged_with_an_edit():
            self.git(self.wt, "fetch", "-q", "origin", "main")
            self.git(self.wt, "merge", "-q", "--no-commit", "--no-ff", "FETCH_HEAD")
            with open(os.path.join(self.wt, "README"), "w") as f:
                f.write("resolved by hand\n")
            self.git(self.wt, "commit", "-qam", "Merge main")
        self.done_after(merged_with_an_edit)
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        words = self.said()
        self.assertNotIn("Nothing on", words)
        self.assertIn(f"This checkout (login-part-2; its branch {self.branch} is gone here) has a merge commit after it "
                      "with edits of its own that main doesn't have (\"Merge main\"): to hand it in, put it on a new "
                      "branch, push it, open its pull request, and run ready again with --pr <its number>", words)

    def merge_with_an_edit(self, cwd=None):
        """A merge of main with an edit of its own (a conflict resolved by hand, say): its sha."""
        cwd = cwd or self.wt
        self.git(cwd, "fetch", "-q", "origin", "main")
        self.git(cwd, "merge", "-q", "--no-commit", "--no-ff", "FETCH_HEAD")
        with open(os.path.join(cwd, "only-in-merge.txt"), "w") as f:
            f.write("saved only in the merge\n")
        self.git(cwd, "add", "only-in-merge.txt")
        self.git(cwd, "commit", "-qm", "Merge main")
        return self.git(cwd, "rev-parse", "HEAD")

    def test_a_merges_own_edits_are_pushed_with_the_rest(self):
        """Review round 2: #2's branch checked out and pushed, then a local merge with edits of its own: the push that
        takes it to #2 is said, never "end your turn" without it."""
        self.renamed_with_a_second_pr()
        self.merge_with_an_edit()
        words = self.said("--pr", "2")
        self.assertIn("This checkout has 1 commit #2 doesn't (\"Merge main\"): push it first (`git push origin "
                      "HEAD:login-part-2`", words)

    def test_a_merges_own_edits_are_named_when_cherry_picked(self):
        """Review round 2: a merge with edits of its own can't be cherry-picked: named, with how to see its edits;
        a clean merge has nothing of its own and isn't named."""
        self.renamed_with_a_second_pr()
        self.git(self.wt, "push", "-q", "origin", "login-part-2:other-part")
        self.assertEqual(self.open_pr("other-part", "Other part"), 3)
        self.git(self.wt, "fetch", "-q", "origin", "other-part")
        retry = self.commit("again.txt", "again\n", "Try again")
        merge = self.merge_with_an_edit()
        words = self.said("--pr", "3")
        self.assertNotIn("git push", words)
        self.assertIn(f"(`git cherry-pick {retry}`), and its merge commit \"Merge main\" has edits of its own that a "
                      f"cherry-pick leaves out: redo that merge there and bring those edits over (`git show "
                      f"--remerge-diff {merge}` shows them).", words)
        self.git(self.wt, "reset", "-q", "--hard", retry)
        self.git(self.wt, "fetch", "-q", "origin", "main")
        self.git(self.wt, "merge", "-q", "--no-ff", "-m", "Clean merge", "FETCH_HEAD")
        words = self.said("--pr", "3")
        self.assertIn("This checkout has 1 commit #3 doesn't (\"Try again\")", words)
        self.assertNotIn("Clean merge", words)

    def test_merge_edits_beside_a_follow_up_are_named(self):
        """Review round 2: plain ready offering a follow-up for ordinary commits also says the merge's own edits it
        leaves out."""
        def both():
            self.more_work()
            self.merge_with_an_edit()
        self.done_after(both)
        words = self.said()
        also = ("Its branch also has a merge commit after it with edits of its own that main doesn't have (\"Merge "
                "main\"), which a follow-up leaves out (it cherry-picks ordinary commits): to hand it in, put it on a new "
                "branch")
        self.assertIn("Its branch has 1 change since that main doesn't have", words)
        self.assertIn(also, words)
        # final check: once a follow-up carries the ordinary commit, the merge's own edits are still said
        self.ok("follow-up", self.key)
        words = self.said()
        self.assertIn("Its follow-up task Retry keeps the login carries its later commits.", words)
        self.assertIn(also, words)
        self.assertNotIn("End your turn", words)

    def test_a_clean_merge_is_never_said_to_have_edits(self):
        """Final check: a merge of main with nothing of its own beside a later commit: the follow-up is offered, and no
        merge edits are said."""
        def both():
            self.more_work()
            self.git(self.wt, "fetch", "-q", "origin", "main")
            self.git(self.wt, "merge", "-q", "--no-ff", "-m", "Clean merge", "FETCH_HEAD")
        self.done_after(both)
        words = self.said()
        self.assertIn("Its branch has 1 change since that main doesn't have", words)
        self.assertNotIn("merge commit", words)
        # last final check: an octopus merge (git makes one only when nothing conflicts) has no edits of its own either
        for side in ("side-a", "side-b"):
            self.git(self.wt, "branch", side, "HEAD")
        for side in ("side-a", "side-b"):
            self.git(self.wt, "switch", "-q", side)
            self.commit(f"{side}.txt", f"{side}\n", f"Work on {side}")
        self.git(self.wt, "switch", "-q", self.branch)
        self.git(self.wt, "merge", "-q", "--no-ff", "-m", "Clean octopus", "side-a", "side-b")
        self.assertNotIn("merge commit", self.said())

    def to_main(self, sha, *how):
        """sha's change put on GitHub's main (cherry-picked there by hand, say), and this repo told."""
        self.git(self.repo, "fetch", "-q", "origin", "main")
        self.git(self.repo, "merge", "-q", "--ff-only", "FETCH_HEAD")
        self.git(self.repo, "cherry-pick", *how, sha)
        self.git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.git(self.repo, "fetch", "-q", "origin")

    def test_merge_edits_already_on_main_are_not_said(self):
        """Last final check: main fast-forwarded to the very merge commit with an edit of its own, then one more
        commit on the branch: the follow-up is offered for it, and the merge's edits are not said as missing."""
        def merged_then_more():
            self.merge_with_an_edit()
            self.git(self.wt, "push", "-q", "origin", "HEAD:main")
            self.git(self.repo, "fetch", "-q", "origin")
            self.git(self.repo, "merge", "-q", "--ff-only", "origin/main")
            self.more_work()
        self.done_after(merged_then_more)
        words = self.said()
        self.assertIn("Its branch has 1 change since that main doesn't have (\"Retry keeps the login\")", words)
        self.assertNotIn("merge commit", words)

    def test_a_rebased_checkout_never_says_nothing_to_land(self):
        """The Assistant's answer (1): renamed and rebased after the squash merge, its one commit's patch put on main
        and then reverted there: by patch it's "already on main", yet main lacks it. Its merged head isn't under it
        any more; #630: its change isn't on main now, so it's offered as work left, and the follow-up it names, run as
        said, carries it; never "nothing"."""
        self.done_after(self.more_work)
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.git(self.wt, "fetch", "-q", "origin", "main")
        self.git(self.wt, "rebase", "-q", "FETCH_HEAD")
        tip = self.git(self.wt, "rev-parse", "HEAD")
        self.to_main(tip, "-x")  # a copy on main, not this very commit
        self.git(self.repo, "revert", "--no-edit", "HEAD")
        self.git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.git(self.repo, "fetch", "-q", "origin")
        words = self.said()
        self.assertNotIn("Nothing on", words)
        self.assertNotIn("nothing to carry", words)
        self.assertIn(f"This checkout (login-part-2; its branch {self.branch} is gone here) has 1 change since that main "
                      "doesn't have (\"Retry keeps the login\")", words)
        # nothing differs: nothing to land, said plainly
        self.git(self.wt, "reset", "-q", "--hard", "origin/main")
        self.assertIn("Nothing on this checkout", self.said())
        # the name given back and the follow-up run as said: its branch carries the reverted change
        self.git(self.wt, "reset", "-q", "--hard", tip)
        cmds = re.findall(r"`([^`]*)`", words)
        self.git(self.wt, *shlex.split(next(c for c in cmds if " branch -m " in c))[3:])
        self.ok(*next(c for c in self.commands(words) if c[1] == "follow-up")[1:])
        n = self.task(self.task()["after_merge"]["follow_up"]["ref"])
        self.assertEqual(self.git(self.repo, "show", f"{n['branch']}:retry.txt"), "retry keeps the login")

    def test_a_commit_already_on_the_base_is_not_carried(self):
        """The Assistant's answer (3): ready --pr 2 names a commit only this checkout has; once its change is
        cherry-picked onto main by hand, git cherry tells it's there, and it isn't offered."""
        self.renamed_with_a_second_pr()
        only = self.commit("twice.txt", "retry twice\n", "Retry twice")
        self.assertIn("This checkout has 1 commit #2 doesn't (\"Retry twice\")", self.said("--pr", "2"))
        self.to_main(only)
        words = self.said("--pr", "2")
        self.assertNotIn("This checkout has", words)
        self.assertNotIn("git push", words)

    def test_a_rebased_checkout_is_read_against_its_base(self):
        """Last final check: renamed, rebased onto main after the squash merge (its merged head no longer under it),
        then a merge with an edit of its own: never "nothing came after it"."""
        self.done_after(self.more_work)
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.git(self.wt, "fetch", "-q", "origin", "main")
        self.git(self.wt, "rebase", "-q", "FETCH_HEAD")
        self.git(self.wt, "switch", "-q", "-c", "side")
        self.commit("side.txt", "side\n", "Side work")
        self.git(self.wt, "switch", "-q", "login-part-2")
        self.git(self.wt, "merge", "-q", "--no-ff", "--no-commit", "side")
        with open(os.path.join(self.wt, "only-in-merge.txt"), "w") as f:
            f.write("saved only in the merge\n")
        self.git(self.wt, "add", "only-in-merge.txt")
        self.git(self.wt, "commit", "-qm", "Merge side")
        words = self.said()
        self.assertNotIn("Nothing on", words)
        self.assertIn("(\"Merge side\")", words)
        self.assertIn("run ready again with --pr <its number>", words)

    def test_commits_after_a_follow_up_on_a_renamed_checkout_are_said(self):
        """Final check: a follow-up carries the commits up to its tip; the checkout renamed and committed more after:
        those are named with how to hand them in, never "end your turn"."""
        self.done_after(self.more_work)
        self.ok("follow-up", self.key)
        carried = self.task()["after_merge"]["follow_up"]["tip"]
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.assertIn("carries its later commits. End your turn.", self.said())
        self.commit("save.txt", "save it\n", "Save another login fix")
        words = self.said()
        self.assertIn(f"Its follow-up task Retry keeps the login carries its later commits up to {carried[:9]}. This "
                      f"checkout (login-part-2; its branch {self.branch} is gone here) has 1 change since then that it doesn't carry "
                      "(\"Save another login fix\"): to hand it in, put it on a new branch", words)
        self.assertNotIn("End your turn", words)
        # last final check: that change cherry-picked onto main by hand is on its base: not offered again
        self.to_main(self.git(self.wt, "rev-parse", "HEAD"), "-x")  # a copy on main, not this very commit
        self.assertIn("carries its later commits. End your turn.", self.said())

    def test_a_base_setting_with_no_branch_gives_no_add(self):
        """Review round 2: this repo's Base branch setting names a branch that's gone: add --pr would refuse, so ready
        says so and prints no add; nothing is fetched or made."""
        self.renamed_with_a_second_pr()
        self.th.write_settings({"tasks": {"base": "release-removed"}})
        # final check: a branch whose name only ends in it (ls-remote's tail match) is not it
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "team/release-removed", "main")
        before = self.refs()
        words = self.said("--pr", "2")
        self.assertIn("This repo's base branch is release-removed (Shepherdr settings > Tasks > Base branch), but: There "
                      "is no branch release-removed here or on origin.", words)
        self.assertNotIn(" add ", words)
        self.assertEqual(self.refs(), before)
        self.assertEqual(self.git(self.repo, "for-each-ref", "refs/remotes/origin/release-removed"), "")
        # a branch the remote has and its fetch tracks: add will find it, so ready prints add
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "release", "main")
        self.th.write_settings({"tasks": {"base": "release"}})
        self.assertIn("goes in as a task of its own", self.said("--pr", "2"))
        self.assertEqual(self.git(self.repo, "for-each-ref", "refs/remotes/origin/release", "refs/heads/release"), "",
                         "nothing fetched or made")

    def test_an_untracked_base_gets_the_command_that_tracks_it(self):
        """The Assistant's answer (2): add --pr only where add's own base lookup would find the base. A single-branch
        clone's fetch doesn't track release, so ready says so, gives the one command that tracks it, then add --pr;
        run as said, add takes #2 (#630: which targets release itself, so add's own base is that one too)."""
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "release", "main")
        self.renamed_with_a_second_pr(base="release")
        self.th.write_settings({"tasks": {"base": "release"}})
        self.git(self.repo, "config", "remote.origin.fetch", "+refs/heads/main:refs/remotes/origin/main")
        before = self.refs()
        words = self.said("--pr", "2")
        self.assertEqual(self.refs(), before, "ready fetched or made nothing")
        self.assertIn("(this repo's base branch release isn't tracked here, and add needs it: that makes it tracked), "
                      "then `", words)
        fetch = shlex.split(next(c for c in re.findall(r"`([^`]*)`", words) if c.startswith("git ")))
        self.assertEqual(fetch, ["git", "-C", self.repo, "config", "--add", "remote.origin.fetch",
                                 "+refs/heads/release:refs/remotes/origin/release"])
        # add before the fetch is refused, as ready said; after it, add takes the pull request
        add = next(c for c in self.commands(words) if c[1] == "add")
        r = self.ht(*add[1:])
        self.assertNotEqual(r["code"], 0)
        self.assertIn("There is no branch release here or on origin.", r["err"] + r["out"])
        self.git(self.repo, *fetch[3:])
        out = self.ok(*add[1:])
        new = re.search(r"its key, for commands only: ([A-Z]+-\d+)", out).group(1)
        n = self.task(new)
        self.assertEqual((n["pr"]["number"], n["pr"]["taken"], n.get("base")), (2, True, "release"))
        self.assertEqual(sum(1 for c in re.findall(r"`([^`]*)`", words) if c.startswith("git ")), 1, words)

    def test_the_pull_request_is_checked_as_its_new_task_will_take_it(self):
        """Review round 1: the first task's base is release; #2 is from main into release. The new task's add --pr
        (with this repo's base, main) refuses it as from its base, so ready does too, before printing it."""
        self.git(self.repo, "push", "-q", "origin", "main:release")
        self.more_work()
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.set_task(base="release", base_set=True)
        self.assertEqual(self.open_pr("main", "Main into release", base="release"), 2)
        words = self.said("--pr", "2")
        self.assertIn("Pull request #2 is from this task's base branch.", words)
        self.assertNotIn(" add ", words)

    def test_the_existing_checks_refuse_a_pull_request_it_cant_take(self):
        self.renamed_with_a_second_pr()
        d = self.gh_state()
        d["prs"][1]["state"] = "CLOSED"
        with open(os.path.join(self.th.hcdir, "gh.json"), "w") as f:
            json.dump(d, f)
        words = self.said("--pr", "2")
        self.assertIn("Pull request #2 is closed: only an open one can be taken.", words)
        self.assertNotIn(" add ", words)

    def test_a_detached_head_and_uncommitted_work_are_still_refused_as_before(self):
        self.renamed_with_a_second_pr()
        with open(os.path.join(self.wt, "retry.txt"), "a") as f:
            f.write("not committed\n")
        self.assertIn("has uncommitted changes", self.said("--pr", "2"))
        self.git(self.wt, "checkout", "-q", "--", "retry.txt")
        self.git(self.wt, "switch", "-q", "--detach", "HEAD")
        words = self.said("--pr", "2")
        self.assertIn("HEAD is on a detached commit", words)
        self.assertNotIn(" add ", words)
        self.assertNotIn("Assistant", words)

    def test_without_pr_it_names_the_way_with_no_assistant(self):
        self.renamed_with_a_second_pr()
        words = self.said()
        self.assertNotIn("Assistant for", words)
        self.assertIn(f"{self.branch} is gone here, so there is nothing to switch back to", words)
        self.assertIn(f"ready {self.key} --folder {self.repo} --pr <its number>`", words)

    # ---- dmalis/shepherdr#630: ready says "nothing to land" only when it has proven it -------------------------------

    def rebased(self):
        """More work after the merge, the branch renamed and rebased onto main (its merged head no longer under it):
        its tip."""
        self.done_after(self.more_work)
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.git(self.wt, "fetch", "-q", "origin", "main")
        self.git(self.wt, "rebase", "-q", "FETCH_HEAD")
        return self.git(self.wt, "rev-parse", "HEAD")

    def looked(self, words, verb):
        """Runs the git command ready said to look with (in its checkout, or this repo for its branch): its output."""
        look = shlex.split(next(c for c in re.findall(r"`([^`]*)`", words) if c.startswith("git ") and f" {verb} " in c))
        self.assertEqual(look[:2], ["git", "-C"])
        self.assertIn(look[2], (self.wt, self.repo))
        return self.git(look[2], *look[3:])

    def test_a_fast_forward_then_a_revert_on_main_is_work_left(self):
        """main fast-forwarded to the rebased checkout, then its commit reverted there: the checkout is under main, yet
        main lacks its change. Never "nothing"; the command it gives shows the change."""
        tip = self.rebased()
        self.git(self.wt, "push", "-q", "origin", "HEAD:main")
        self.git(self.repo, "fetch", "-q", "origin")
        self.git(self.repo, "merge", "-q", "--ff-only", "origin/main")
        self.git(self.repo, "revert", "--no-edit", tip)
        self.git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.git(self.repo, "fetch", "-q", "origin")
        words = self.said()
        self.assertNotIn("Nothing on", words)
        self.assertNotIn("End your turn", words)
        self.assertIn("(retry.txt)", words)
        self.assertIn("run ready again with --pr <its number>", words)
        self.assertIn("retry keeps the login", self.looked(words, "diff"))

    def test_the_same_tree_after_a_cherry_pick_on_main_is_nothing_to_land(self):
        """The rebased checkout's commit cherry-picked onto main (a copy): their trees are the same, so nothing is
        left, and ready says so instead of a recovery."""
        tip = self.rebased()
        self.to_main(tip, "-x")
        words = self.said()
        self.assertNotIn("rewritten", words)
        self.assertNotIn("--pr <its number>", words)
        self.assertIn("already on main: nothing to carry. End your turn.", words)

    def test_a_base_gone_here_gives_cant_tell_never_end_your_turn(self):
        """The task's saved base deleted locally and from the remote-tracking refs: ready can't compare, so it says so
        with the command that shows its later commit, never "End your turn"."""
        self.git(self.repo, "push", "-q", "origin", "origin/main:refs/heads/release")
        self.git(self.repo, "fetch", "-q", "origin")
        self.done_after(self.more_work)
        self.set_task(base="release", base_set=True)
        self.git(self.repo, "update-ref", "-d", "refs/remotes/origin/release")
        self.assertEqual(self.git(self.repo, "for-each-ref", "refs/heads/release", "refs/remotes/origin/release"), "")
        words = self.said()
        self.assertNotIn("End your turn", words)
        self.assertNotIn("Nothing on", words)
        self.assertIn("can't tell", words)
        self.assertIn("Retry keeps the login", self.looked(words, "log"))

    def tracks_only_main(self):
        self.git(self.repo, "config", "remote.origin.fetch", "+refs/heads/main:refs/remotes/origin/main")

    def test_a_pull_request_into_release_in_a_main_only_clone(self):
        """#2 targets release, and this clone's fetch tracks main only: add --pr would be refused, so ready gives the one
        command that tracks release first; run as said, add takes #2 onto release."""
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "release", "main")
        self.tracks_only_main()
        self.renamed_with_a_second_pr(base="release")
        before = self.refs()
        words = self.said("--pr", "2")
        self.assertEqual(self.refs(), before, "ready fetched or made nothing")
        self.assertIn("(#2 merges into release, which isn't tracked here, and add needs it: that makes it tracked), "
                      "then `", words)
        track = shlex.split(next(c for c in re.findall(r"`([^`]*)`", words) if c.startswith("git ")))
        self.assertEqual(track, ["git", "-C", self.repo, "config", "--add", "remote.origin.fetch",
                                 "+refs/heads/release:refs/remotes/origin/release"])
        add = next(c for c in self.commands(words) if c[1] == "add")
        r = self.ht(*add[1:])
        self.assertNotEqual(r["code"], 0)
        self.assertIn("There is no branch release here or on origin.", r["err"] + r["out"])
        self.git(self.repo, *track[3:])
        out = self.ok(*add[1:])
        n = self.task(re.search(r"its key, for commands only: ([A-Z]+-\d+)", out).group(1))
        self.assertEqual((n["pr"]["number"], n["pr"]["taken"], n.get("base")), (2, True, "release"))

    def test_patch_equivalence_is_read_against_the_pull_requests_target(self):
        """#2 targets release: a commit only this checkout has is still named once its copy is on main, and no longer
        once its copy is on release."""
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "release", "main")
        self.git(self.repo, "fetch", "-q", "origin")
        self.renamed_with_a_second_pr(base="release")
        only = self.commit("twice.txt", "retry twice\n", "Retry twice")
        named = "This checkout has 1 commit #2 doesn't (\"Retry twice\")"
        self.assertIn(named, self.said("--pr", "2"))
        self.to_main(only)
        self.assertIn(named, self.said("--pr", "2"), "main isn't where #2 goes")
        self.git(self.repo, "switch", "-q", "-c", "rel", "origin/release")
        self.git(self.repo, "cherry-pick", only)
        self.git(self.repo, "push", "-q", "origin", "HEAD:release")
        self.git(self.repo, "switch", "-q", "main")
        self.git(self.repo, "fetch", "-q", "origin")
        self.assertNotIn("This checkout has", self.said("--pr", "2"))

    def test_a_commit_a_follow_up_carried_is_not_offered_again_after_a_reset(self):
        """Its follow-up carries the later commit; the checkout reset back, the same change committed again and the
        branch renamed: that change isn't offered a second time."""
        self.done_after(self.more_work)
        self.ok("follow-up", self.key)
        self.git(self.wt, "reset", "-q", "--hard", "HEAD~1")
        self.commit("retry.txt", "retry keeps the login\n", "Retry keeps the login, redone")
        self.set_task(after_merge_looked=0)
        self.ok("tick")
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        words = self.said()
        self.assertNotIn("redone", words)
        self.assertNotIn(f"follow-up {self.key}", words)
        self.assertIn("Its follow-up task Retry keeps the login carries its later commits. End your turn.", words)
        self.assertEqual(sum(1 for t in self.th.tasks() if t.get("title", "").startswith("Retry keeps the login")), 1)

    def on_github(self, branch, *steps):
        """Each step (git args) run on GitHub's branch in this repo, then pushed there and this repo told."""
        self.git(self.repo, "fetch", "-q", "origin")
        self.git(self.repo, "switch", "-q", "-C", "scratch", f"origin/{branch}")
        for step in steps:
            self.git(self.repo, *step)
        self.git(self.repo, "push", "-q", "origin", f"HEAD:{branch}")
        self.git(self.repo, "switch", "-q", "main")
        self.git(self.repo, "fetch", "-q", "origin")
        return self.git(self.repo, "rev-parse", f"origin/{branch}")

    def test_a_rebase_that_took_a_commit_main_reverted_since_gives_cant_tell(self):
        """#630 review: main gains an unrelated file, the checkout rebases onto it, then main takes the checkout's change
        and reverts the unrelated one. Its own work is on main, yet its tree has a file main dropped, and nothing tells
        that file's commit from its own: can't tell, with the command to look; never offered again, never "End your
        turn"."""
        self.done_after(self.more_work)
        with open(os.path.join(self.repo, "other.txt"), "w") as f:
            f.write("main's own\n")
        other = self.on_github("main", ("add", "--", os.path.join(self.repo, "other.txt")),
                               ("commit", "-q", "-m", "Main's own file"))
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.git(self.wt, "fetch", "-q", "origin", "main")
        self.git(self.wt, "rebase", "-q", "FETCH_HEAD")
        tip = self.git(self.wt, "rev-parse", "HEAD")
        self.on_github("main", ("cherry-pick", "-x", tip), ("revert", "--no-edit", other))
        words = self.said()
        self.assertNotIn("End your turn", words)
        self.assertNotIn("has 1 change since", words)
        self.assertIn("can't tell", words)
        self.assertIn("other.txt", words)
        self.assertNotIn("refs/", words)
        self.assertIn("Retry keeps the login", self.looked(words, "log"))

    def test_a_commit_main_holds_but_the_pull_requests_target_lacks_is_named(self):
        """#630 review: #2 targets release; a commit only this checkout has is merged into main's history (the task's old
        base), never into #2 or release: still named. Cherry-picked onto release and reverted there, it's named too."""
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "release", "main")
        self.git(self.repo, "fetch", "-q", "origin")
        self.renamed_with_a_second_pr(base="release")
        only = self.commit("twice.txt", "retry twice\n", "Retry twice")
        named = "This checkout has 1 commit #2 doesn't (\"Retry twice\")"
        self.on_github("main", ("merge", "-q", "--no-ff", "--no-edit", only))
        self.assertIn(named, self.said("--pr", "2"), "main's history isn't where #2 goes")
        self.on_github("release", ("cherry-pick", only), ("revert", "--no-edit", "HEAD"))
        self.assertIn(named, self.said("--pr", "2"), "reverted on release: not there now")
        # #630 review 2: the very commit merged into release (held there by history), then that merge reverted
        self.on_github("release", ("merge", "-q", "--no-ff", "--no-edit", only), ("revert", "--no-edit", "-m", "1", "HEAD"))
        words = self.said("--pr", "2")
        self.assertIn("can't tell whether 1 commit (\"Retry twice\") is this checkout's own", words,
                      "merged into release and reverted: named, never dropped")
        self.assertNotIn("git cherry-pick", words)
        self.on_github("release", ("cherry-pick", only))
        self.assertNotIn("This checkout has", self.said("--pr", "2"))

    def test_a_follow_up_reset_after_a_rename_offers_the_work_again(self):
        """#630 review 3: its follow-up carries Retry; the checkout renamed, then the follow-up's branch reset to main:
        ready offers Retry again, never "carries its later commits"."""
        self.done_after(self.more_work)
        self.ok("follow-up", self.key)
        self.assertIn("carries its later commits", self.said())
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        follow = self.task(self.task()["after_merge"]["follow_up"]["ref"])
        self.git(follow["worktree"], "reset", "-q", "--hard", "origin/main")
        words = self.said()
        self.assertNotIn("carries its later commits", words)
        self.assertNotIn("End your turn", words)
        self.assertIn("(\"Retry keeps the login\")", words)

    def test_a_commit_the_pull_request_reverted_is_named_never_dropped(self):
        """#630 review 3 and 4: #2's branch has Retry and then a revert of it; the checkout has Retry and Time out. Time
        out is carried; Retry is in #2's history, its change gone there: history can't tell whose it is, so it is
        named with the command to look, never carried or dropped unsaid."""
        self.renamed_with_a_second_pr()
        self.on_github("login-part-2", ("revert", "--no-edit", "HEAD"))
        self.commit("timeout.txt", "time out\n", "Time out")
        words = self.said("--pr", "2")
        self.assertIn("This checkout has 1 commit #2 doesn't (\"Time out\")", words)
        pick = shlex.split(next(c for c in re.findall(r"`([^`]*)`", words) if c.startswith("git cherry-pick")))
        self.assertEqual([self.git(self.wt, "log", "-1", "--format=%s", c) for c in pick[2:]], ["Time out"])
        self.assertIn("can't tell whether 1 commit (\"Retry keeps the login\") is this checkout's own", words)
        self.assertIn("Retry keeps the login", self.looked(words, "log"))

    def test_what_a_rebase_onto_the_target_took_is_never_carried(self):
        """#630 review 3: #2 into release, opened before release gained legacy.txt; the checkout rebased onto release
        (taking legacy.txt), then committed more; release reverted legacy.txt: only the checkout's own commit is
        carried, never the one it took from release."""
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "release", "main")
        self.git(self.repo, "fetch", "-q", "origin")
        self.renamed_with_a_second_pr(more=False, base="release")
        with open(os.path.join(self.repo, "legacy.txt"), "w") as f:
            f.write("legacy\n")
        legacy = self.on_github("release", ("add", "--", os.path.join(self.repo, "legacy.txt")),
                                ("commit", "-q", "-m", "Legacy setting"))
        self.git(self.wt, "fetch", "-q", "origin")
        self.git(self.wt, "rebase", "-q", "origin/release")
        self.commit("twice.txt", "retry twice\n", "Retry twice")
        self.on_github("release", ("revert", "--no-edit", legacy))
        words = self.said("--pr", "2")
        self.assertIn("This checkout has 1 commit #2 doesn't (\"Retry twice\")", words)
        pick = shlex.split(next(c for c in re.findall(r"`([^`]*)`", words) if c.startswith("git cherry-pick")))
        self.assertEqual([self.git(self.wt, "log", "-1", "--format=%s", c) for c in pick[2:]], ["Retry twice"])
        # review 4: the reverted one it took from release is named, never carried
        self.assertIn("can't tell whether 1 commit (\"Legacy setting\")", words)

    def test_a_rewritten_checkout_without_its_merged_head_here_gives_cant_tell(self):
        """#630 review 2: rebased with two commits; main fast-forwarded to the first, took a copy of the second, then
        reverted the first. Its merged head is gone here (pruned): its own newest commit is on main, yet nothing bounds
        which earlier ones are its own, and its tree differs: can't tell, never "already on main"."""
        self.done_after(self.more_work)
        self.commit("timeout.txt", "time out\n", "Time out")
        self.git(self.wt, "branch", "-m", self.branch, "login-part-2")
        self.git(self.wt, "fetch", "-q", "origin", "main")
        self.git(self.wt, "rebase", "-q", "FETCH_HEAD")
        tip = self.git(self.wt, "rev-parse", "HEAD")
        self.git(self.wt, "push", "-q", "origin", "HEAD~1:main")
        self.on_github("main", ("cherry-pick", "-x", tip), ("revert", "--no-edit", f"{tip}~1"))
        self.set_task(merged_head="1" * 40, merged_head_by="github")
        words = self.said()
        self.assertNotIn("End your turn", words)
        self.assertNotIn("already on main", words)
        self.assertIn("can't tell", words)
        self.assertIn("Retry keeps the login", self.looked(words, "log"))

    def test_a_target_fetched_by_hand_still_gets_the_command_that_tracks_it(self):
        """#630 review: origin/release exists from a one-off fetch, but no refspec maps it: git branch --track would
        refuse, so the track command is still given first; run as said, add takes #2 onto release."""
        self.git(self.repo, "--git-dir", self.th.gh_remote, "branch", "release", "main")
        self.tracks_only_main()
        self.git(self.repo, "fetch", "-q", "origin", "release:refs/remotes/origin/release")
        self.renamed_with_a_second_pr(base="release")
        words = self.said("--pr", "2")
        self.assertIn("(#2 merges into release, which isn't tracked here, and add needs it: that makes it tracked)", words)
        track = shlex.split(next(c for c in re.findall(r"`([^`]*)`", words) if c.startswith("git ")))
        self.git(self.repo, *track[3:])
        add = next(c for c in self.commands(words) if c[1] == "add")
        n = self.task(re.search(r"its key, for commands only: ([A-Z]+-\d+)", self.ok(*add[1:])).group(1))
        self.assertEqual((n["pr"]["number"], n.get("base")), (2, "release"))


class AcceptCardArtifacts(unittest.TestCase):
    """SHEP-96: the Accept card links the task's other artifacts (a research report) beside its proof."""

    def test_its_other_artifacts_since_it_started(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.proof as proof
        arts = [{"id": "report-0003", "title": "SHEP-1: Three options", "task": "SHEP-1", "at": 300},
                {"id": "proof-0002", "title": "SHEP-1: Reactions · Proof", "task": "SHEP-1", "at": 200, "files": ["recipe.json"]},
                {"id": "other-0004", "title": "SHEP-2: Elsewhere", "task": "SHEP-2", "at": 400},
                {"id": "old-0001", "title": "SHEP-1: Before it started", "task": "SHEP-1", "at": 50}]
        s = Store([{"id": 1, "title": "Reactions", "state": "ready", "started": 100, "agents": []}])
        t = s.data["tasks"][0]
        with mock.patch.object(proof, "artifacts_of", lambda folder: arts):
            self.assertEqual(proof.task_artifacts(s, t, {"id": "proof-0002"}), [{"id": "report-0003", "title": "SHEP-1: Three options"}])
            self.assertEqual([a["id"] for a in proof.task_artifacts(s, t)], ["report-0003", "proof-0002"])
            # 3.2: an artifact is a page (its files include index.html), one kind only: one that isn't a page yet is no proof
            self.assertIsNone(proof.find_proof(s, t))
            arts[1]["files"] = ["index.html", "shot.png"]
            self.assertEqual(proof.find_proof(s, t), {"id": "proof-0002", "title": "SHEP-1: Reactions · Proof"})
            self.assertEqual(proof.find_proof(s, t, "report-0003")["id"], "report-0003")
            with self.assertRaises(Exception):
                proof.find_proof(s, t, "nope-0009")
            # the one published as its proof (shepherdr-artifact publish --proof) wins over a title, whatever it is called
            arts[0].update(files=["index.html"], proof=True)
            self.assertEqual(proof.find_proof(s, t), {"id": "report-0003", "title": "SHEP-1: Three options"})
            # one from before it started, or another task's, never
            arts[3].update(files=["index.html"], proof=True)
            arts[0]["proof"] = arts[1]["files"] = None
            self.assertIsNone(proof.find_proof(s, t))


class ProofFromAnotherFolder(unittest.TestCase):
    """A proof published from a scratch folder (shepherdr-artifact publish --task, the real command on a throwaway
    home) is found by ready --proof in its task's folder; one an older shepherdr-artifact filed under the scratch folder
    is found by its id too."""

    def setUp(self):
        import shutil
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="shepherdr-proof-elsewhere-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.task_folder, self.scratch = os.path.join(self.home, "proj"), os.path.join(self.home, "scratch")
        os.makedirs(os.path.join(self.scratch, "page"))
        os.makedirs(self.task_folder)
        os.makedirs(os.path.join(self.home, ".herdr", "tasks"))
        with open(os.path.join(self.home, ".herdr", "tasks", "proj.json"), "w") as f:
            json.dump({"prefix": "SHEP", "folder": self.task_folder, "tasks": [{"id": 1}]}, f)
        with open(os.path.join(self.scratch, "page", "index.html"), "w") as f:
            f.write("<!doctype html><title>x</title><h1>Proof</h1>")

    def publish(self, *args):
        tool = os.path.join(ROOT, "mods", "artifacts", "bin", "shepherdr-artifact")
        env = {**os.environ, "HOME": self.home, "SHEPHERDR_ARTIFACT_CHROME": ""}
        for k in ("SHEPHERDR_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "HC_TERMINAL_ID", "SHEPHERDR_BROWSER_TASK"):
            env.pop(k, None)
        p = subprocess.run([sys.executable, "-B", tool, "publish", "page", "--title", "Reactions · Proof", "--json", *args],
                           cwd=self.scratch, env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def found(self, given=None):
        from unittest import mock
        sys.path.insert(0, BIN)
        from shepherdr_task import proof, store
        s = Store([{"id": 1, "title": "Reactions", "state": "doing", "started": 0, "agents": []}])
        s.loc["folder"] = self.task_folder
        with mock.patch.object(proof, "ARTIFACTS", os.path.join(self.home, ".herdr", "artifacts")), \
                mock.patch.object(store, "HOME", self.home):
            return proof.find_proof(s, s.data["tasks"][0], given)

    def test_published_from_a_scratch_folder_ready_finds_it(self):
        a = self.publish("--task", "SHEP-1", "--proof")
        self.assertEqual(a["folder"], self.task_folder)
        self.assertEqual(self.found(a["id"]), {"id": a["id"], "title": "Reactions · Proof"})
        self.assertEqual(self.found()["id"], a["id"])  # ready without --proof finds it too

    def test_a_proof_an_older_version_filed_under_the_scratch_folder_is_found_by_its_id(self):
        a = self.publish("--task", "SHEP-1", "--proof", "--folder", self.scratch)  # where an older one put it
        self.assertEqual(a["folder"], self.scratch)
        self.assertEqual(self.found(a["id"])["id"], a["id"])
        with self.assertRaisesRegex(Exception, "No artifact nope-0009"):
            self.found("nope-0009")


class TaskFlow(unittest.TestCase):
    """SHEP-170's task flow fixes, in a throwaway git repo and store; hc and gh are never run."""

    def setUp(self):
        from unittest import mock
        import shutil
        sys.path.insert(0, BIN)
        from cmdspace import commands
        self.commands, self.mock = commands, mock
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.main, wt = os.path.join(self.root, "repo"), os.path.join(self.root, "wt")
        self.git(self.root, "init", "-q", "-b", "main", self.main)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(self.main, "config", k, v)
        self.commit(self.main, "base")
        self.git(self.main, "worktree", "add", "-q", "-b", "task/1", wt, "HEAD")
        self.live = []
        self.said = []
        self.store = Store([{"id": 1, "title": "Flow", "state": "running", "mode": "worktree", "worktree": wt,
                             "branch": "task/1", "base": "main", "start": self.git(wt, "rev-parse", "HEAD"), "agents": [],
                             "started": 1}])
        self.store.loc["folder"] = self.main
        self.task = self.store.data["tasks"][0]
        self.patch(commands, "open_store", lambda args, write=True, wait=None: self.store)
        self.patch(commands, "view", lambda s, t, live=None, helpers=(): dict(t))
        self.patch(commands, "say", lambda args, v, text: self.said.append(text))
        self.patch(commands, "live_agents", lambda key: self.live)
        self.patch(commands, "detail", lambda k: k)

    def patch(self, mod, name, value):
        p = self.mock.patch.object(mod, name, value)
        p.start()
        self.addCleanup(p.stop)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, cwd, words, file=None):
        if file:
            with open(os.path.join(cwd, file), "a") as f:
                f.write(words + "\n")
            self.git(cwd, "add", file)
        self.git(cwd, "commit", "-q", "--allow-empty", "-m", words)
        return self.git(cwd, "rev-parse", "HEAD")

    def args(self, **kw):
        import argparse
        return argparse.Namespace(**{"id": "SHEP-1", "json": True, "folder": None, **kw})

    def test_delete_removes_a_clean_worktree_but_keeps_local_files(self):
        wt = self.task["worktree"]
        self.commit(wt, "committed work", "tracked.txt")
        path = os.path.join(wt, "untracked.txt")
        with open(path, "w") as f:
            f.write("keep this")
        task = self.task
        self.commands.cmd_rm(self.args())
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(self.git(self.main, "branch", "--list", "task/1").strip("* "), "+ task/1")
        self.store.data["tasks"].append(task)
        os.remove(path)
        # dmalis/shepherdr#326: its commit is on its remote, so the branch holds nothing only it has
        remote = os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        self.git(wt, "push", "-q", "origin", "task/1")
        self.commands.cmd_rm(self.args())
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(self.git(self.main, "branch", "--list", "task/1"), "")

    def test_delete_keeps_a_branch_with_commits_not_pushed_or_merged(self):
        """dmalis/shepherdr#326: Delete says "Its branch and files are left alone"; 3.2.22's cleanup deleted a clean
        worktree's branch with commits nowhere else (git branch -D). Kept, with why; pushed or merged, it goes."""
        wt = self.task["worktree"]
        tip = self.commit(wt, "work only this branch has", "tracked.txt")
        self.commands.cmd_rm(self.args())
        self.assertTrue(os.path.isdir(wt))
        self.assertEqual(self.git(self.main, "rev-parse", "task/1"), tip)
        self.assertIn("1 commit not pushed or merged", self.said[-1])
        # merged into its base: nothing only it has, so it goes
        self.store.data["tasks"].append(self.task)
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.commands.cmd_rm(self.args())
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(self.git(self.main, "branch", "--list", "task/1"), "")

    def test_delete_keeps_new_files_the_repo_s_status_hides(self):
        """A4 review: with status.showUntrackedFiles=no, git status hid a new file and git worktree remove deleted it."""
        wt = self.task["worktree"]
        self.git(self.main, "config", "status.showUntrackedFiles", "no")
        notes = os.path.join(wt, "notes.md")
        with open(notes, "w") as f:
            f.write("only here")
        self.commands.cmd_rm(self.args())
        self.assertTrue(os.path.isfile(notes))
        self.assertIn("Check for local changes or files there", self.said[-1])

    def test_delete_asks_the_remote_not_a_ref_left_from_a_deleted_base(self):
        """A4 review: a stacked task's base was deleted on its remote; the remote-tracking ref left behind held its
        commit, so Delete took the branch, and that ref was then the only one keeping it. And a task started on a
        detached commit, untouched, was kept as if it had a commit of its own."""
        wt = self.task["worktree"]
        remote = os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        self.task["base"] = "feature"
        tip = self.commit(wt, "the base's work, then this task's", "tracked.txt")
        self.git(self.main, "update-ref", "refs/remotes/origin/feature", tip)  # a fetch from before it was deleted there
        self.commands.cmd_rm(self.args())
        self.assertTrue(os.path.isdir(wt))
        self.assertEqual(self.git(self.main, "rev-parse", "task/1"), tip)
        # Final check: started on a detached commit (its base a sha) no branch holds: that sha is no ref, so it's kept
        self.store.data["tasks"].append(self.task)
        self.task["base"] = tip
        self.commands.cmd_rm(self.args())
        self.assertTrue(os.path.isdir(wt))
        self.assertEqual(self.git(self.main, "for-each-ref", "--contains", tip, "--format=%(refname)", "refs/heads"),
                         "refs/heads/task/1")
        # another branch holds it: nothing only this one has, so it goes
        self.store.data["tasks"].append(self.task)
        self.git(self.main, "branch", "keep", tip)
        self.commands.cmd_rm(self.args())
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(self.git(self.main, "branch", "--list", "task/1"), "")

    def test_unknown_agent_and_reviewer_settings_say_how_to_fix_them(self):
        from shepherdr_task import settings
        for key in ("agent", "reviewer"):
            with self.subTest(key=key), self.assertRaisesRegex(settings.Fail, f"Settings › Tasks.*{key}=claude"):
                settings.set_task({}, key, "sleep")
        for role in ("agent", "reviewer"):
            with self.subTest(role=role):
                task = {**self.task, role: "sleep", "set": {"review": "on"}}
                with self.assertRaisesRegex(settings.Fail, f"Unknown {role.title()} 'sleep'"):
                    settings.task_settings(self.store, task)

    def test_switch_moves_the_task_to_the_given_space(self):
        """#837: an explicit --space wins over the old agent's shepherdr.task.space label."""
        self.task["space"] = "sp-a"
        self.live = [{"address": "t1", "status": {"state": "working"}, "labels": {"shepherdr.task.space": "sp-a"}}]
        got = []
        self.patch(self.commands, "agent_running", lambda k: True)
        self.patch(self.commands, "refresh_sessions", lambda *a: None)
        self.patch(self.commands, "run", lambda *a, **k: None)
        self.patch(self.commands, "start_again", lambda s, t, space, *a, **k: (got.append(space), ({"address": "t2", "agent": "claude"}, False))[1])
        self.commands.cmd_switch(self.args(space="sp-b", agent="claude", argv=None, parent="t9", keep=False))
        self.assertEqual(got, ["sp-b"])
        got.clear()
        self.commands.cmd_switch(self.args(space=None, agent="claude", argv=None, parent=None, keep=False))
        self.assertEqual(got, ["sp-a"])  # none given: the old agent's own space

    def switch_events(self, me=None, state="working", when_idle=False, argv='["claude", "--model", "opus"]'):
        """cmd_switch with the old agent t1 on session S1: what it ran, in order."""
        self.live = [{"address": "t1", "status": {"state": state}, "labels": {"shepherdr.task.space": "sp-a"}}]
        self.task["agents"] = [{"address": "t1", "agent": "claude", "argv": ["claude"], "at": 1, "session": "S1"}]
        events = []
        self.patch(self.commands, "agent_running", lambda k: True)
        self.patch(self.commands, "refresh_sessions", lambda *a: None)
        self.patch(self.commands, "stop_note", lambda *a, **k: None)
        self.patch(self.commands, "unarchive", lambda *a: None)
        self.patch(self.commands, "parent_for", lambda parent, space: parent)
        self.patch(self.commands, "run", lambda argv, **k: events.append(("run", argv)))
        import shepherdr_task.launch_gate as launch_gate
        self.patch(launch_gate, "person", lambda args=None: not me)  # an agent's own terminal (its hc get faked)

        def launch(s, t, argv, space, message=None, parent=None, resume=None, role=None, **kw):
            events.append(("launch", resume, message))
            return {"address": "t2", "agent": "claude", "argv": argv}
        self.patch(self.commands, "launch", launch)
        env = {k: v for k, v in os.environ.items() if k != "HC_TERMINAL_ID"}
        if me:
            env["HC_TERMINAL_ID"] = me
        with self.mock.patch.dict(os.environ, env, clear=True):
            self.commands.cmd_switch(self.args(space=None, agent=None, argv=argv, parent=None,
                                               keep=False, when_idle=when_idle))
        return events

    def test_a_restart_refuses_a_command_that_isnt_an_agent(self):
        """dmalis/shepherdr#560 (upstream 1610): `switch --argv '["sleep", …]'` took over as `sleep`, which ended at once,
        every restart. A restart starts only Claude Code or Codex, its argv given or resolved."""
        self.live = [{"address": "t1", "status": {"state": "idle"}, "labels": {"shepherdr.task.space": "sp-a"}}]
        self.task["agents"] = [{"address": "t1", "agent": "claude", "argv": ["claude"], "at": 1, "session": "S1"}]
        started = []
        for name, f in (("agent_running", lambda k: True), ("refresh_sessions", lambda *a: None), ("unarchive", lambda *a: None),
                        ("stop_note", lambda *a, **k: None), ("parent_for", lambda parent, space: parent),
                        ("run", lambda argv, **k: started.append(argv)), ("launch", lambda *a, **k: started.append(a))):
            self.patch(self.commands, name, f)
        for cmd in (self.commands.cmd_switch, self.commands.cmd_resume):
            if cmd is self.commands.cmd_resume:
                self.live = []  # its agent gone: resume starts one
            with self.assertRaisesRegex(self.commands.Fail, r"^sleep isn't an agent CLI, so it can't take over .*Claude "
                                                            r"Code \(claude\) or Codex \(codex\)"):
                cmd(self.args(space="sp-a", agent=None, argv='["sleep", "600"]', parent=None, keep=False, when_idle=False))
        self.assertEqual(started, [], "nothing ended, nothing started")
        # resolved from its last start (an earlier `start --argv`): refused as before
        self.live = [{"address": "t1", "status": {"state": "idle"}, "labels": {"shepherdr.task.space": "sp-a"}}]
        self.task["agents"][0].update(argv=["sleep", "600"], agent="sleep")
        with self.assertRaisesRegex(self.commands.Fail, "Unknown Agent 'sleep'"):
            self.commands.cmd_switch(self.args(space=None, agent=None, argv=None, parent=None, keep=False, when_idle=False))
        self.assertEqual(started, [])

    def test_switch_ends_the_old_agent_before_resuming_its_session(self):
        """SHEP-211: switch resumed the old agent's session while the old agent was mid-turn, then killed it: the
        new agent sat on "Interrupted" with no message (a false "needs you"). Now the old one ends first, and the
        resumed session gets a first message to carry on."""
        events = self.switch_events()
        self.assertEqual(events[0], ("run", ["hc", "kill", "t1"]))
        self.assertEqual([e[0] for e in events], ["run", "launch"])
        _, resume, message = events[1]
        # #1056: the mode a new session would get (none set on this home: default), not the old session's
        self.assertEqual(resume, ["claude", "--model", "opus", "--permission-mode", "default", "--resume", "S1"])
        self.assertEqual(unmarked(message), self.commands.SWITCH_NUDGE)
        self.assertEqual(self.said[-1], '"Flow": claude t2 resumed its session, t1 ended')

    def test_a_paused_task_restarted_on_a_new_agent_stays_paused(self):
        """dmalis/shepherdr#756: a restart (its agent, model or settings changed) told a paused task's new session to
        carry on: its turn ended the pause, and it came back under Needs you. Now it resumes quietly, still Paused."""
        self.task.update(stopped_by="you", stopped_why="Stopped by you", stopped_at=5, stopped_turns={"t1": 4})
        events = self.switch_events(state="idle")
        self.assertEqual([e[0] for e in events], ["run", "launch"])
        self.assertIsNone(events[1][2])  # no "carry on" nudge
        self.assertEqual((self.task["stopped_by"], self.task["stopped_at"], self.task["stopped_turns"]), ("you", 5, {}))

    def test_a_paused_task_moved_to_another_agent_holds_its_handoff_till_it_resumes(self):
        """dmalis/shepherdr#756 (review): Claude to Codex starts a new session, whose handoff was its first message: a
        turn that ended the pause. Now the new agent starts with none, and the handoff waits, held for the task, sent
        once the person carries it on (asks.held_back)."""
        import shepherdr_task.news as news
        held = []
        self.patch(news, "hold", lambda address, text, **k: held.append((address, text, k)))
        self.task.update(stopped_by="you", stopped_why="Stopped by you", stopped_at=5, stopped_turns={"t1": 4})
        events = self.switch_events(state="idle", argv='["codex"]')
        self.assertEqual([e[0] for e in events], ["run", "launch"])
        self.assertEqual(events[1][1:], (None, None))  # a new session, with no first message
        [(address, text, k)] = held
        self.assertEqual(address, "t2")
        self.assertEqual(k["for_task"], self.store.key(self.task))
        self.assertEqual(k["keep_ms"], news.TASK_KEEP_MS)
        self.assertTrue(text)  # its handoff, kept whole
        self.assertEqual(self.task["stopped_by"], "you")

    def test_chat_picker_resumes_the_idle_session_without_a_new_message(self):
        events = self.switch_events(state="idle", when_idle=True)
        self.assertEqual(events, [
            ("run", ["hc", "kill", "t1"]),
            ("launch", ["claude", "--model", "opus", "--permission-mode", "default", "--resume", "S1"], None),
        ])

    def test_chat_picker_leaves_a_working_session_running(self):
        with self.assertRaisesRegex(self.commands.Fail, "Wait for this turn to finish"):
            self.switch_events(when_idle=True)
        self.assertEqual(self.said, [])

    def test_a_resumed_claude_starts_in_the_configured_mode(self):
        """#1056: Claude Code resumes a session in the permission mode it ended in (a stuck agent left in plan or
        ask came back so after switch). The resume says the mode a new session gets: argv's own, else its
        --settings', the folder's settings, then the person's ~/.claude/settings.json."""
        from shepherdr_task import launch
        from unittest import mock
        d = tempfile.mkdtemp()
        home, folder = os.path.join(d, "claude"), os.path.join(d, "repo")
        os.makedirs(home)
        os.makedirs(os.path.join(folder, ".claude"))
        with open(os.path.join(home, "settings.json"), "w") as f:
            json.dump({"permissions": {"defaultMode": "auto"}}, f)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": home}):
            self.assertEqual(launch.resume_argv(["claude"], "S1", folder), ["claude", "--permission-mode", "auto", "--resume", "S1"])
            with open(os.path.join(folder, ".claude", "settings.json"), "w") as f:
                json.dump({"permissions": {"defaultMode": "acceptEdits"}}, f)
            self.assertEqual(launch.resume_argv(["claude"], "S1", folder)[1:3], ["--permission-mode", "acceptEdits"])
            argv = ["claude", "--settings", json.dumps({"permissions": {"defaultMode": "plan"}})]
            self.assertEqual(launch.resume_argv(argv, "S1", folder)[3:5], ["--permission-mode", "plan"])
            # said already: kept as it is
            for argv in (["claude", "--permission-mode", "bypassPermissions"], ["claude", "--dangerously-skip-permissions"]):
                self.assertEqual(launch.resume_argv(argv, "S1", folder), argv + ["--resume", "S1"])
        # Codex's sandbox is in its argv already
        self.assertEqual(launch.resume_argv(["codex", "-s", "read-only"], "S1"), ["codex", "resume", "-s", "read-only", "S1"])

    def test_a_dont_ask_default_never_starts_a_worker(self):
        """#1110: the person's defaultMode dontAsk started every worker (a switch's too) refusing each edit, command and
        question card. A worker starts in the default mode instead (it asks on its card), and its start says so; a mode
        its own argv says stays."""
        from shepherdr_task import launch
        from unittest import mock
        d = tempfile.mkdtemp()
        home, folder = os.path.join(d, "claude"), os.path.join(d, "repo")
        os.makedirs(home)
        os.makedirs(folder)
        with open(os.path.join(home, "settings.json"), "w") as f:
            json.dump({"permissions": {"defaultMode": "dontAsk"}}, f)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": home}):
            self.assertTrue(launch.dont_ask_default(["claude"], folder))
            argv = launch.own_argv(["claude", "go"], folder)
            self.assertEqual(argv[argv.index("--permission-mode") + 1], "default")
            # once: its argv given again (revive, a resume) adds no second flag
            self.assertEqual(launch.own_argv(argv, folder).count("--permission-mode"), 1)
            self.assertEqual(launch.resume_argv(["claude"], "S1", folder), ["claude", "--permission-mode", "default", "--resume", "S1"])
            for argv in (["claude", "--permission-mode", "dontAsk"], ["claude", "--dangerously-skip-permissions"], ["codex"]):
                self.assertFalse(launch.dont_ask_default(argv, folder), argv)
            a = launch.own_argv(["claude", "--permission-mode", "auto"], folder)
            self.assertEqual(a[a.index("--permission-mode") + 1], "auto")
            with open(os.path.join(home, "settings.json"), "w") as f:
                json.dump({"permissions": {"defaultMode": "auto"}}, f)
            self.assertFalse(launch.dont_ask_default(["claude"], folder))
            self.assertNotIn("--permission-mode", launch.own_argv(["claude", "go"], folder))

    def test_an_agent_switching_itself_ends_after_the_new_one_starts(self):
        """SHEP-211: ending the caller first would end the switch command with it."""
        events = self.switch_events(me="t1")
        self.assertEqual([e[0] for e in events], ["launch", "run"])
        self.assertEqual(events[1], ("run", ["hc", "kill", "t1"]))

    def settings(self, d):
        import shepherdr_task.settings as settings
        f = os.path.join(self.root, "shepherdr.json")
        with open(f, "w") as fh:
            json.dump(d, fh)
        self.patch(settings, "SETTINGS", f)
        return settings

    def test_suggested_next_message_in_the_brief(self):
        """SHEP-186: a worker's brief says whether its replies end with a suggested next message: on by default,
        and off when Settings › Agents turns it off (the agent then writes no suggest line)."""
        settings = self.settings({})
        from shepherdr_task.reply_note import SETTINGS_ON  # dmalis/shepherdr#499: the Assistant's line, one rule
        self.assertIn("- Suggested replies: " + SETTINGS_ON,
                      settings.settings_block(self.store, self.task))
        settings = self.settings({"everywhere": {"agents": {"suggestions": False}}})
        self.assertIn("- Suggested replies: off (no suggested replies) (your setting everywhere)",
                      settings.settings_block(self.store, self.task))

    def test_a_running_task_keeps_its_briefs_review(self):
        """#750: Review turned on everywhere while a task runs: its brief said off, so show and ready say off too."""
        settings = self.settings({})
        self.task["agents"] = [{"argv": ["claude"], "agent": "claude"}]
        settings.keep_review(self.store, self.task)  # its brief: Review off
        self.task["review_gate"] = True
        self.commit(self.task["worktree"], "work", "a.txt")
        self.task["head"] = self.git(self.task["worktree"], "rev-parse", "HEAD")
        self.settings({"everywhere": {"tasks": {"review_rounds": 3}}})
        self.assertEqual(settings.review_limits(self.store, self.task)[0], False)
        self.assertIn("- Review: off", settings.settings_block(self.store, self.task))
        self.assertIsNone(self.commands.review_refusal(self.store, self.task, self.task["worktree"]))
        # A fresh brief (a task started now) gets today's: on, three rounds, and ready waits for one.
        settings.keep_review(self.store, self.task)
        self.assertEqual(settings.review_limits(self.store, self.task), (True, 3))
        self.assertIn("isn't reviewed", self.commands.review_refusal(self.store, self.task, self.task["worktree"]))
        # Turned off again meanwhile: still on for this one, as its brief said.
        self.settings({})
        self.assertEqual(settings.review_limits(self.store, self.task), (True, 3))

    def test_a_running_task_keeps_its_briefs_round_cap_over_its_own_review_on(self):
        """dmalis/shepherdr#527: the Assistant set Review on for this task (--set review=on) and its brief said at most 4
        rounds (Everywhere's then). The setting changes to 1 mid-task (or goes missing): reviewed, ready and show still
        say 4, and show says the number is its brief's."""
        settings = self.settings({"everywhere": {"tasks": {"review_rounds": 4}}})
        self.task["agents"] = [{"argv": ["claude"], "agent": "claude"}]
        settings.set_task(self.task, "review", "on")
        settings.keep_review(self.store, self.task)  # its brief: Review on (the task's), 4 rounds (Everywhere's)
        self.assertEqual(self.task["brief_review"], {"on": True, "by": "task", "rounds": 4, "rounds_by": "all",
                                                    "final_check": False})
        for now, usual in (({"everywhere": {"tasks": {"review_rounds": 1}}}, 1), ({}, 3)):
            self.settings(now)
            self.assertEqual(settings.review_limits(self.store, self.task), (True, 4), now)
            block = settings.settings_block(self.store, self.task, sources=True)
            # dmalis/shepherdr#602: with what its repo's tasks get now beside it
            self.assertIn(f"- Review rounds: at most 4 (its brief's: your setting everywhere when it started; usually {usual} here)", block)
            self.assertIn("- Review: on (set for this task before Shepherdr asked the person)", block)
        # its own --set review.rounds still wins at once, and says so
        settings.set_task(self.task, "review.rounds", "2")
        self.assertEqual(settings.review_limits(self.store, self.task), (True, 2))
        self.assertIn("- Review rounds: at most 2 (set for this task before Shepherdr asked the person; usually 3 here)",
                      settings.settings_block(self.store, self.task, sources=True))

    def test_rounds_inherited_overridden_and_kept_from_the_brief(self):
        """dmalis/shepherdr#602: Review rounds says where its number comes from. Inherited: the repo's 2 (this repo's
        setting), with no usual beside it. Overridden: the task's own 7, the repo's usual 2 beside it, in show only (its
        brief says just who set it). Kept from its brief: the repo changes to 5 while it runs; it keeps 2, its brief's, with
        the usual 5 beside it. A 0 in the settings is Review off, never the source of Herdr's 3."""
        repo = self.store.loc["folder"]
        settings = self.settings({"everywhere": {"tasks": {"review_rounds": 4}}, "repos": {repo: {"tasks": {"review_rounds": 2}}}})
        rounds = lambda: next(x for x in settings.task_settings(self.store, self.task) if x["label"] == "Review rounds")
        self.assertEqual((rounds()["value"], rounds()["by"], rounds().get("usual")), (2, "repo", None))
        self.assertIn("- Review rounds: at most 2 (this repo's setting)\n", settings.settings_block(self.store, self.task, sources=True))
        settings.set_task(self.task, "review.rounds", "7")
        self.assertEqual((rounds()["value"], rounds()["by"], rounds()["usual"]), (7, "task", 2))
        self.assertIn("- Review rounds: at most 7 (set for this task before Shepherdr asked the person; usually 2 here)",
                      settings.settings_block(self.store, self.task, sources=True))
        self.assertIn("- Review rounds: at most 7 (set for this task before Shepherdr asked the person)\n", settings.settings_block(self.store, self.task))
        settings.set_task(self.task, "review.rounds", "")
        self.task["agents"] = [{"argv": ["claude"], "agent": "claude"}]
        settings.keep_review(self.store, self.task)
        self.assertEqual((self.task["brief_review"]["rounds"], self.task["brief_review"]["rounds_by"]), (2, "repo"))
        settings = self.settings({"repos": {repo: {"tasks": {"review_rounds": 5}}}})
        self.assertEqual((rounds()["value"], rounds()["by"], rounds()["kept"], rounds()["usual"]), (2, "repo", True, 5))
        self.assertIn("- Review rounds: at most 2 (its brief's: this repo's setting when it started; usually 5 here)",
                      settings.settings_block(self.store, self.task, sources=True))
        # Review off in the settings (0) and on for this task: Herdr's 3, from no layer
        self.task.pop("brief_review")
        settings = self.settings({"repos": {repo: {"tasks": {"review_rounds": 0}}}})
        settings.set_task(self.task, "review", "on")
        self.assertEqual((rounds()["value"], rounds()["by"]), (3, None))

    def test_a_broken_codex_sandbox_is_in_the_brief(self):
        """SHEP-227 (#998): Codex's sandbox can't start here: a Codex worker's or reviewer's brief says so and why, and
        tells it to leave the sandbox on and tell the person. A Claude-only task, or a sandbox that starts, says nothing."""
        import shepherdr_task.sandbox as sandbox
        settings = self.settings({})
        broken = {"error": "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted", "bwrap": "/usr/bin/bwrap", "userns": True}
        self.patch(sandbox, "check", lambda fresh=False: broken)
        self.assertNotIn("- Sandbox:", settings.settings_block(self.store, self.task, argv=["claude"]))
        block = settings.settings_block(self.store, self.task, argv=["codex", "--no-daemon", "-s", "workspace-write"])
        self.assertIn("- Sandbox: Codex's sandbox can't start on this machine (bwrap: loopback: Failed RTM_NEWADDR", block)
        self.assertIn("Don't loosen the sandbox yourself: tell the person", block)
        # full access runs no sandbox: nothing to say
        self.assertNotIn("- Sandbox:", settings.settings_block(self.store, self.task,
                                                                argv=["codex", "--dangerously-bypass-approvals-and-sandbox"]))
        # a Claude worker with a Codex reviewer: the review can't read files, so it is said too
        self.settings({"everywhere": {"tasks": {"review_rounds": 1}, "reviewer": {"agent": "codex"}}})
        self.assertIn("- Sandbox: Codex's sandbox", settings.settings_block(self.store, self.task, argv=["claude"]))
        self.patch(sandbox, "check", lambda fresh=False: None)
        self.assertNotIn("- Sandbox:", settings.settings_block(self.store, self.task, argv=["codex", "--no-daemon"]))

    def reviewed_task(self):
        self.settings({"everywhere": {"tasks": {"review_rounds": 3}}})
        self.task["review_gate"] = True
        wt = self.task["worktree"]
        head = self.commit(wt, "work", "a.txt")
        self.task["reviews"] = [{"round": 1, "result": "report", "at": 2, "head": head}]
        return wt

    def refusal(self):
        wt = self.task["worktree"]
        self.task["head"] = self.git(wt, "rev-parse", "HEAD")
        return self.commands.review_refusal(self.store, self.task, wt)

    def test_a_clean_merge_from_the_base_needs_no_new_round(self):
        """#741: merging the base into a reviewed branch, cleanly, keeps it reviewed."""
        wt = self.reviewed_task()
        self.assertIsNone(self.refusal())
        self.commit(self.main, "another task", "b.txt")
        self.git(wt, "merge", "-q", "--no-edit", "main")
        self.assertIsNone(self.refusal())
        self.commit(self.main, "and another", "c.txt")
        self.git(wt, "merge", "-q", "--no-edit", "main")
        self.assertIsNone(self.refusal())  # twice over
        self.commit(wt, "a fix of its own", "a.txt")
        self.assertIn("isn't reviewed", self.refusal())

    def test_a_merge_with_more_in_it_needs_a_round(self):
        wt = self.reviewed_task()
        self.commit(self.main, "another task", "b.txt")
        self.git(wt, "merge", "-q", "--no-edit", "main")
        with open(os.path.join(wt, "b.txt"), "a") as f:
            f.write("slipped in\n")
        self.git(wt, "commit", "-q", "-a", "--amend", "--no-edit")
        self.assertIn("isn't reviewed", self.refusal())

    def test_a_merge_with_conflicts_needs_a_round(self):
        wt = self.reviewed_task()
        self.commit(self.main, "the same file", "a.txt")
        subprocess.run(["git", "-C", wt, "merge", "-q", "--no-edit", "main"], capture_output=True)
        with open(os.path.join(wt, "a.txt"), "w") as f:
            f.write("resolved\n")
        self.git(wt, "commit", "-q", "-a", "--no-edit")
        self.assertIn("isn't reviewed", self.refusal())

    def lines_file(self, cwd, name, lines, words):
        with open(os.path.join(cwd, name), "w") as f:
            f.write("".join(f"{x}\n" for x in lines))
        self.git(cwd, "add", name)
        self.git(cwd, "commit", "-q", "-m", words)
        return self.git(cwd, "rev-parse", "HEAD")

    def test_the_same_own_changes_on_a_newer_base_need_no_round(self):
        """#1178: a reviewed branch moved onto a newer base (here a rebase, which no merge walk sees) changes
        what it changed before: its review holds. Something of its own since still needs a round."""
        wt = self.reviewed_task()
        self.commit(self.main, "another task", "b.txt")
        self.git(wt, "rebase", "-q", "main")
        self.assertIsNone(self.refusal())
        self.commit(wt, "a fix of its own", "a.txt")
        self.assertIn("isn't reviewed", self.refusal())

    def test_a_conflict_resolved_keeping_both_sides_needs_no_round(self):
        """#1178: merging main hit a conflict next to the task's lines; resolved by keeping both, the task adds and
        takes away the same lines as reviewed. Dropping main's line instead is a change of its own."""
        wt = self.task["worktree"]
        self.settings({"everywhere": {"tasks": {"review_rounds": 3}}})
        self.task["review_gate"] = True
        self.lines_file(self.main, "a.txt", ["one", "two", "three", "four"], "lines")
        self.git(wt, "merge", "-q", "--no-edit", "main")
        head = self.lines_file(wt, "a.txt", ["one", "TWO", "three", "four"], "the task's line")
        self.task["reviews"] = [{"round": 1, "result": "report", "at": 2, "head": head}]
        self.lines_file(self.main, "a.txt", ["one", "two", "THREE", "four"], "main's line")
        self.assertNotEqual(subprocess.run(["git", "-C", wt, "merge", "-q", "--no-edit", "main"], capture_output=True).returncode, 0)
        self.lines_file(wt, "a.txt", ["one", "TWO", "THREE", "four"], "merged main, both kept")
        self.assertIsNone(self.refusal())
        self.git(wt, "reset", "-q", "--hard", head)
        subprocess.run(["git", "-C", wt, "merge", "-q", "--no-edit", "main"], capture_output=True)
        self.lines_file(wt, "a.txt", ["one", "TWO", "three", "four"], "merged main, its line dropped")
        self.assertIn("isn't reviewed", self.refusal())

    def test_reviewed_spends_no_round_on_a_clean_merge(self):
        """#1178: out of rounds, an agent that merged main ran `reviewed` again, was refused and waited for its
        Assistant's review-more. A commit that only adds the base to a reviewed one is said so, with no round used."""
        import argparse
        wt = self.reviewed_task()
        self.task["reviews"] += [{"round": 2, "result": "report", "at": 3, "head": self.task["reviews"][0]["head"]},
                                 {"round": 3, "result": "report", "at": 4, "head": self.task["reviews"][0]["head"]}]
        self.commit(self.main, "another task", "b.txt")
        self.git(wt, "merge", "-q", "--no-edit", "main")
        self.commands.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=True, folder=None, report="", commit=None))
        self.assertEqual(len(self.task["reviews"]), 3)
        self.assertIn("its review holds, no round used", self.said[-1])
        self.commit(wt, "a fix of its own", "a.txt")
        with self.assertRaises(self.commands.Fail):
            self.commands.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=True, folder=None, report="", commit=None))

    def test_a_fix_after_the_last_round_goes_ready_unreviewed(self):
        """#1557: "at most 1 round" ran 13: ready refused the fix of the last findings and the Assistant was told to add
        a round each time. Now the number of rounds is what the person asked for: ready takes the last fix unreviewed,
        `reviewed` past the limit says to say ready, and every agent's words say so (nobody adds a round on their own)."""
        import argparse
        from shepherdr_task import templates
        wt = self.reviewed_task()
        head = self.task["reviews"][0]["head"]
        self.commit(wt, "fix round 1's majors", "a.txt")
        self.assertIn("2 of 3 rounds left", self.refusal())  # rounds left: still reviewed first
        self.task["reviews"] += [{"round": 2, "result": "report", "at": 3, "head": head},
                                 {"round": 3, "result": "report", "at": 4, "head": head}]
        self.commit(wt, "fix round 3's majors", "b.txt")
        self.assertIsNone(self.refusal())
        self.assertNotIn("review_out", self.task)
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=True, folder=None, report="", commit=None))
        self.assertIn("say ready", str(e.exception))
        self.assertIn("wasn't reviewed again", str(e.exception))
        self.assertNotIn("review-more", str(e.exception))
        texts = {}
        for name in ("worker.md", "reviewer.md", "assistant.md"):
            with open(os.path.join(ROOT, "templates", name)) as f:
                texts[name] = f.read()
        for words in (templates.WORKER_MD, texts["worker.md"]):
            self.assertIn(templates.ROUNDS_MUST_RULE, words)
            self.assertIn(templates.ROUNDS_GATE_RULE, words)
            self.assertIn(templates.ROUNDS_DELTA_RULE, words)
            self.assertNotIn("only your Assistant can add a round", words)
            self.assertNotIn("needs a round of its own", words)
        for words in (templates.REVIEWER_MD, texts["reviewer.md"]):
            self.assertIn(templates.REVIEWER_FIXCHECK_RULE, words)
            self.assertIn("could plausibly go wrong in this repo", words)
            self.assertNotIn(templates.REVIEWER_FIXCHECK_OLD, words)
        [line] = [x for x in texts["assistant.md"].splitlines() if x.startswith("- A task's Review rounds")]
        self.assertIn("Never add a round on your own", line)
        self.assertIn("wasn't reviewed again", line)
        self.assertNotIn("needs a round of its own", texts["assistant.md"])
        with open(os.path.join(BIN, "shepherdr_task", "launch.py")) as f:
            self.assertIn("wasn't reviewed again", f.read())
        # unedited old templates get today's words
        self.assertIn(templates.WORKER_MD_BEFORE_LIMIT_ROUNDS, templates.OLD_WORKERS)
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, mock.patch.object(templates, "TEMPLATES", d):
            with open(os.path.join(d, "reviewer.md"), "w") as f:
                f.write(templates.TEMPLATE_HEADS["reviewer"] + templates.REVIEWER_MD_BEFORE_FIXCHECK)
            self.assertEqual(templates.instructions("reviewer"), templates.REVIEWER_MD.strip())

    def test_out_of_rounds_needs_you_whatever_its_line_says(self):
        """#784: ready refused for rounds, the worker's status line "waiting for a review round" is no work of its own."""
        from shepherdr_task import agents, base
        t = base.now()
        self.task.update(started=t - 3600000, agents=[{"address": "t1", "at": t - 3600000}],
                         progress={"text": "Out of review rounds: waiting for a review round", "set": t - 60000, "at": t - 60000})
        live = [{"address": "t1", "status": {"state": "idle"}, "status_ms": t - 120000}]
        self.patch(agents, "agent_log", lambda *a, **k: None)
        self.assertEqual(agents.task_status(self.task, live)[0], "working")  # its own line: on its own review
        self.task["review_out"] = t - 90000
        self.assertEqual(agents.task_status(self.task, live)[:2], ("needs", "reply"))

    def test_out_of_rounds_after_fixing_a_conflict_needs_you_at_once(self):
        """#1040: a conflict its agent fixed by merging the base, then ready refused for rounds: its fresh status
        line kept it Working on the conflict, and only the 20-minute stall reached the Assistant."""
        from shepherdr_task import agents, base
        t = base.now()
        self.task.update(started=t - 3600000, agents=[{"address": "t1", "at": t - 3600000}],
                         attention="Conflicts with main", attention_at=t - 600000,
                         progress={"text": "Merging main in", "set": t - 300000, "at": t - 300000})
        live = [{"address": "t1", "status": {"state": "idle"}, "status_ms": t - 5000}]
        self.patch(agents, "agent_log", lambda *a, **k: None)
        self.assertEqual(agents.task_status(self.task, live)[0], "working")  # on the conflict
        self.task["review_out"] = t - 5000
        self.assertEqual(agents.task_status(self.task, live), ("needs", "reply", "Out of review rounds"))
        # still at it (its turn not ended yet): Working
        self.assertEqual(agents.task_status(self.task, [{**live[0], "status": {"state": "working"}}])[0], "working")

    def test_ready_pushes_only_what_the_remote_lacks(self):
        """#795: the branch already on its remote at its tip: no push through a pre-push hook that fails."""
        import shepherdr_task.github as github
        wt, remote = self.task["worktree"], os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        self.commit(wt, "work", "a.txt")
        self.git(wt, "push", "-q", "--no-verify", "origin", "task/1")  # by hand
        hooks = os.path.join(self.main, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        with open(os.path.join(hooks, "pre-push"), "w") as f:
            f.write("#!/bin/sh\necho 'over the time budget' >&2\nexit 1\n")
        os.chmod(os.path.join(hooks, "pre-push"), 0o755)
        asked = []

        def gh(*a, **k):
            asked.append(a[:2])
            return (True, "https://github.com/o/r/pull/7", "") if a[:2] == ("pr", "create") else (True, "[]", "")
        self.patch(github, "gh", gh)
        self.assertEqual(github.pr_open(self.store, self.task, "o/r")["number"], 7)
        self.assertIn(("pr", "create"), asked)
        # A commit the remote lacks: pushed, and the hook's failure said.
        self.task.pop("pr")
        self.commit(wt, "more", "a.txt")
        with self.assertRaises(Exception) as e:
            github.pr_open(self.store, self.task, "o/r")
        self.assertIn("Couldn't push task/1", str(e.exception))

    def test_the_pull_request_title_and_body_are_short(self):
        """SHEP-198 (GitHub #924), SHEP-322: the title is the task's title (no task number), and the
        body is the summary, details and proof's title, never the brief."""
        import shepherdr_task.github as github
        wt, remote = self.task["worktree"], os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        self.commit(wt, "work", "a.txt")
        ref = self.store.ref(self.task)
        self.task.update({"title": "Flow", "prompt": "BRIEF-ONLY-LINE do the whole thing", "details": "- Checked the flow",
                          "proof": {"id": "a-1", "title": f"{ref}: Flow · Proof"}})
        asked = []

        def gh(*a, **k):
            asked.append(a)
            return (True, "https://github.com/o/r/pull/9", "") if a[:2] == ("pr", "create") else (True, "[]", "")
        self.patch(github, "gh", gh)
        self.assertEqual(github.pr_open(self.store, self.task, "o/r", "The flow works now")["number"], 9)
        create = next(a for a in asked if a[:2] == ("pr", "create"))
        title, body = create[create.index("--title") + 1], create[create.index("--body") + 1]
        # SHEP-322: the title alone, no task key in the title or the body
        self.assertEqual(title, "Flow")
        self.assertNotIn("BRIEF-ONLY-LINE", body)
        self.assertNotIn(ref, body)
        self.assertIn("The flow works now", body)
        self.assertIn("- Checked the flow", body)
        self.assertIn("Flow · Proof", body)
        self.assertLess(len(body), 400)
        # An older title that starts with its key keeps only the rest.
        self.assertEqual(github.pr_title(self.store, {**self.task, "title": f"{ref} Flow"}), "Flow")

    def test_ready_takes_its_pull_request_out_of_the_merge_queue_to_push(self):
        """#1215: GitHub locks a branch while its pull request sits in the merge queue (here: the remote refuses pushes
        while it is queued). Ready takes it out first, pushes, and it goes back in once its checks pass when the
        person's Merge put it there. Changed on purpose by #882: when their Accept did, the pushed commit is a new one
        their Accept never covered, so it waits for their Accept of it, its card saying so."""
        import shepherdr_task.github as github
        wt, remote = self.task["worktree"], os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        queued_at = self.commit(wt, "work", "a.txt")
        self.git(wt, "push", "-q", "origin", "task/1")
        queued = os.path.join(self.root, "queued")
        open(queued, "w").close()
        with open(os.path.join(remote, "hooks", "pre-receive"), "w") as f:
            f.write(f"#!/bin/sh\nif [ -e '{queued}' ]; then echo 'protected branch hook declined' >&2; exit 1; fi\n")
        os.chmod(os.path.join(remote, "hooks", "pre-receive"), 0o755)
        asked = []

        def gh(*a, **k):
            asked.append(a)
            if a[:2] == ("api", "graphql"):
                q = next(x for x in a if x.startswith("query="))
                if "dequeuePullRequest" in q:
                    os.remove(queued)
                    return True, "{}", ""
                return True, json.dumps({"data": {"repository": {"pullRequest": {
                    "id": "PR_n7", "state": "OPEN", "mergeable": "CONFLICTING", "isInMergeQueue": os.path.exists(queued),
                    "autoMergeRequest": None, "timelineItems": {"nodes": []}}}}}), ""
            if a[:2] == ("pr", "view"):
                return True, "OPEN", ""
            return True, "[]", ""
        self.patch(github, "gh", gh)
        self.task.update(pr={"number": 7, "url": "u7", "repo": "o/r"}, merge_queued=1, state="ready")
        tip = self.commit(wt, "merge main in", "a.txt")
        self.assertEqual(github.pr_open(self.store, self.task, "o/r")["number"], 7)
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "task/1"), tip)
        dequeue = [a for a in asked if any("dequeuePullRequest" in x for x in a)]
        self.assertEqual([x for x in dequeue[0] if x.startswith("id=")], ["id=PR_n7"])
        self.assertNotIn("merge_queued", self.task)  # out of the queue: not "removed" news for the tick
        # Ready then: back in the queue once its checks pass (merge after checks), whatever the merge setting.
        self.patch(self.commands, "github", lambda s: "o/r")
        self.patch(self.commands, "pr_open", lambda s, t, repo, summary=None: t["pr"])
        self.patch(self.commands, "merge_policy", lambda s, t: "ask")
        msg = self.commands.finalize(self.store, self.task)
        self.assertEqual(self.task.get("auto_merge"), "checks")
        self.assertIn("goes back in once its checks pass", msg)
        self.assertNotIn("dequeued", self.task)
        # A later ready (out of the queue now) is the merge setting's again.
        self.task.pop("auto_merge")
        self.commands.finalize(self.store, self.task)
        self.assertNotIn("auto_merge", self.task)
        # the person's Accept put it in the queue (its record: the commit queued then): never back in on its word
        self.task.update(dequeued=1, head=tip, landing_accepted={"head": queued_at, "base": "main"})
        msg = self.commands.finalize(self.store, self.task)
        self.assertNotIn("auto_merge", self.task)
        self.assertNotIn("goes back in", msg)
        self.assertEqual(self.task["waits_why"], f"Waits for you to merge it: your Accept was for commit {queued_at[:7]} "
                                                 f"into main, and it is commit {tip[:7]} into main now.")

    def test_a_queue_that_refuses_to_let_go_is_said(self):
        """#1215: GitHub refusing the dequeue: ready says why it couldn't push, nothing pushed."""
        import shepherdr_task.github as github
        wt, remote = self.task["worktree"], os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        self.commit(wt, "work", "a.txt")

        def gh(*a, **k):
            q = next((x for x in a if x.startswith("query=")), "")
            if "dequeuePullRequest" in q:
                return False, "", "Resource not accessible by integration"
            return True, json.dumps({"data": {"repository": {"pullRequest": {
                "id": "PR_n7", "state": "OPEN", "isInMergeQueue": True, "timelineItems": {"nodes": []}}}}}), ""
        self.patch(github, "gh", gh)
        self.task["pr"] = {"number": 7, "url": "u7", "repo": "o/r"}
        with self.assertRaises(Exception) as e:
            github.pr_push(self.store, self.task, "o/r")
        self.assertIn("out of GitHub's merge queue", str(e.exception))
        self.assertIn("Resource not accessible", str(e.exception))
        self.assertEqual(self.git(self.root, "--git-dir", remote, "branch", "--list", "task/1"), "")

    def test_ready_pushes_when_its_branch_was_deleted_on_the_remote(self):
        """#1497: its branch deleted on the remote, the tracking ref still there: the push leases on "not there" (never
        git's "stale info"). After a merged pull request: said, nothing pushed, never a second one."""
        import shepherdr_task.github as github
        wt, remote = self.task["worktree"], os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        self.commit(wt, "work", "a.txt")
        self.git(wt, "push", "-q", "-u", "origin", "task/1")
        self.git(self.root, "--git-dir", remote, "branch", "-D", "task/1")  # GitHub deleted it; origin/task/1 stays here
        merged = []
        self.patch(github, "gh", lambda *a, **k: (True, json.dumps(merged), ""))
        tip = self.commit(wt, "a follow-up", "a.txt")
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "task/1"), tip)
        self.git(self.root, "--git-dir", remote, "branch", "-D", "task/1")
        merged.append({"number": 7, "url": "u7", "isCrossRepository": False, "baseRefName": "main", "headRefOid": "abc"})
        self.commit(wt, "another follow-up", "a.txt")
        with self.assertRaises(Exception) as e:
            github.pr_push(self.store, self.task, "o/r")
        self.assertIn("Pull request #7 for task/1 is already merged", str(e.exception))
        self.assertEqual(self.git(self.root, "--git-dir", remote, "branch", "--list", "task/1"), "")

    def taking(self, prs):
        """A GitHub remote (a bare repo) and gh answering `pr view` from prs ({number: fields}); what gh was asked."""
        import shepherdr_task.github as github
        remote = os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        self.git(self.main, "push", "-q", "origin", "main")
        asked = []

        def gh(*a, **k):
            asked.append(a)
            if a[:2] == ("pr", "view"):
                v = prs.get(int(a[2]))
                if not v:
                    return False, "", "no pull requests found"
                return True, (v["state"] if "-q" in a else json.dumps({"number": int(a[2]), "url": f"https://github.com/o/r/pull/{a[2]}",
                                                                       "isCrossRepository": False, "baseRefName": "main", **v})), ""
            return (True, "https://github.com/o/r/pull/99", "") if a[:2] == ("pr", "create") else (True, "[]", "")
        self.patch(github, "gh", gh)
        self.patch(self.commands, "gh", gh)
        self.patch(self.commands, "github", lambda s: "o/r")
        return remote, asked

    def test_ready_takes_a_pull_request_on_another_branch(self):
        """#1155: its agent pushed to fix/thing and opened a pull request there, then closed the one on the task branch.
        ready --pr takes the open one: no second pull request, and later commits go to its branch."""
        import shepherdr_task.github as github
        wt = self.task["worktree"]
        tip = self.commit(wt, "the fix", "a.txt")
        remote, asked = self.taking({31: {"state": "OPEN", "headRefName": "fix/thing", "headRefOid": tip}, 30: {"state": "CLOSED"}})
        self.git(wt, "push", "-q", "origin", "task/1:refs/heads/fix/thing")
        self.task["pr"] = {"number": 30, "url": "https://github.com/o/r/pull/30", "repo": "o/r"}  # the closed one
        self.commands.take_pr(self.store, self.task, "#31")
        self.assertEqual(self.task["pr"], {"number": 31, "url": "https://github.com/o/r/pull/31", "repo": "o/r", "taken": True,
                                           "branch": "fix/thing", "lease": tip})
        self.assertEqual(github.pr_open(self.store, self.task, "o/r", "Fixed")["number"], 31)
        self.assertNotIn(("pr", "create"), [a[:2] for a in asked])
        self.assertNotIn(("pr", "edit"), [a[:2] for a in asked])  # its description is its author's
        self.assertEqual(self.git(self.root, "--git-dir", remote, "branch", "--list", "task/1"), "")
        tip = self.commit(wt, "a later fix", "a.txt")
        github.pr_open(self.store, self.task, "o/r")
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "fix/thing"), tip)
        # Taken again: nothing changes. "" lets go of it.
        self.commands.take_pr(self.store, self.task, "31")
        self.assertEqual(self.task["pr"]["number"], 31)
        self.commands.take_pr(self.store, self.task, "")
        self.assertNotIn("pr", self.task)

    def test_a_pull_request_that_cant_be_taken_is_refused(self):
        """--pr: closed, from a fork, merging elsewhere, another task's, or ahead of the task's branch: refused, nothing kept."""
        wt = self.task["worktree"]
        tip = self.commit(wt, "work", "a.txt")
        remote, _ = self.taking({1: {"state": "CLOSED", "headRefName": "x"}, 2: {"state": "OPEN", "headRefName": "x", "isCrossRepository": True},
                                 3: {"state": "OPEN", "headRefName": "x", "baseRefName": "dev", "headRefOid": tip},
                                 4: {"state": "OPEN", "headRefName": "ahead", "headRefOid": "0" * 40}})
        self.git(wt, "push", "-q", "origin", "task/1:refs/heads/ahead")
        other = self.commit(wt, "theirs only", "b.txt")
        self.git(wt, "push", "-q", "-f", "origin", "task/1:refs/heads/ahead")
        self.git(wt, "reset", "-q", "--hard", "HEAD~1")
        for n, said in ((1, "is closed"), (2, "from a fork"), (3, "merges into dev"), (77, "Couldn't find"), ("x", "number")):
            with self.assertRaises(Exception) as e:
                self.commands.take_pr(self.store, self.task, str(n))
            self.assertIn(said, str(e.exception))
        import shepherdr_task.github as github
        prs = {4: {"state": "OPEN", "headRefName": "ahead", "headRefOid": other}}
        self.patch(self.commands, "gh", lambda *a, **k: (True, json.dumps({"number": 4, "url": "u", "baseRefName": "main", **prs[4]}), ""))
        with self.assertRaises(Exception) as e:
            self.commands.take_pr(self.store, self.task, "4")
        self.assertIn("doesn't hold pull request #4's latest commit", str(e.exception))
        self.assertNotIn("pr", self.task)
        self.store.data["tasks"].append({"id": 2, "title": "Other", "state": "ready", "pr": {"number": 4, "repo": "o/r"}})
        self.git(wt, "merge", "-q", "--ff-only", other)
        with self.assertRaises(Exception) as e:
            self.commands.take_pr(self.store, self.task, "4")
        self.assertIn("already", str(e.exception))

    def test_a_new_task_works_on_the_pull_request_it_took(self):
        """#1195 idea 6: add --pr <a bot's pull request>: its worktree starts on that branch, the bot's commits are its work
        (nothing-to-merge never), its brief says so, and ready pushes on top of the bot's branch."""
        import shepherdr_task.github as github
        import shepherdr_task.launch as launch
        prs = {}
        remote, asked = self.taking(prs)
        bot = os.path.join(self.root, "bot")
        self.git(self.root, "clone", "-q", "-b", "main", remote, bot)
        for k, v in (("user.name", "B"), ("user.email", "b@example.com"), ("commit.gpgsign", "false")):
            self.git(bot, "config", k, v)
        self.git(bot, "checkout", "-q", "-b", "deps/bump-x")
        bump = self.commit(bot, "bump x", "deps.txt")
        self.git(bot, "push", "-q", "origin", "deps/bump-x")
        self.store.data["tasks"].append({"id": 2, "title": "Land the bump", "state": "todo", "mode": "worktree", "agents": []})
        t = self.store.data["tasks"][-1]
        prs[12] = {"state": "OPEN", "headRefName": "deps/bump-x", "headRefOid": bump}
        self.patch(launch, "WORKTREES", os.path.join(self.root, "trees"))
        self.patch(launch, "settings_for", lambda s, space: {"tasks": {}})
        self.commands.take_pr(self.store, t, "12")
        self.assertEqual(t["pr"]["branch"], "deps/bump-x")
        wt = launch.folder_for(self.store, t)
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), bump)
        self.assertEqual(t["start"], self.git(self.main, "rev-parse", "main"))
        self.assertFalse(self.commands.in_base(self.store, t))
        self.assertIn("took pull request #12 (branch deps/bump-x)", launch.where_line(t))
        mine = self.commit(wt, "fix the build after the bump", "a.txt")
        self.assertEqual(github.pr_open(self.store, t, "o/r", "The bump lands")["number"], 12)
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "deps/bump-x"), mine)
        self.assertNotIn(("pr", "create"), [a[:2] for a in asked])

    def test_a_taken_pull_request_that_closed_is_said(self):
        """A taken pull request closed meanwhile: ready says so, never a new pull request of the task's own instead."""
        import shepherdr_task.github as github
        wt = self.task["worktree"]
        tip = self.commit(wt, "work", "a.txt")
        remote, asked = self.taking({5: {"state": "CLOSED"}})
        self.git(wt, "push", "-q", "origin", "task/1:refs/heads/theirs")
        self.task["pr"] = {"number": 5, "url": "u", "repo": "o/r", "taken": True, "branch": "theirs"}
        with self.assertRaises(Exception) as e:
            github.pr_open(self.store, self.task, "o/r")
        self.assertIn("which this task took, is closed", str(e.exception))
        self.assertNotIn(("pr", "create"), [a[:2] for a in asked])

    def test_the_same_red_checks_are_told_once(self):
        """#796: after ready again, the same failing checks of the same commit aren't news again."""
        from shepherdr_task import ghnews, base
        self.patch(ghnews, "resting", lambda s, t: {"address": "t1"})
        self.patch(ghnews, "pr_comments", lambda repo, n: [])
        self.patch(ghnews, "log_tail", lambda repo, rid: None)
        self.task.update(state="ready", ready_at=base.now() - 1000, pr={"number": 7, "repo": "o/r", "url": "u"})
        v = {"state": "OPEN", "headRefOid": "abc", "statusCheckRollup": [{"name": "test", "conclusion": "FAILURE", "detailsUrl": "x"}]}
        ghnews.pr_news(self.store, self.task, v, {})
        self.assertIn('Check "test" failed', self.task["pr"].pop("news")["text"])  # told, then ready again
        self.task["ready_at"] = base.now()
        ghnews.pr_news(self.store, self.task, v, {})
        self.assertNotIn("news", self.task["pr"])
        # A new commit's runs failing: news.
        self.task["ready_at"] = base.now() + 1
        ghnews.pr_news(self.store, self.task, {**v, "headRefOid": "def"}, {})
        self.assertIn("news", self.task["pr"])

    def test_an_automation_sets_its_tasks_review(self):
        """#744: auto add/edit --set, kept on the automation and given to each task it adds."""
        import argparse
        from shepherdr_task import automations
        none = dict(title=None, prompt=None, prompt_file=None, every=None, on="ready", match=None, from_=None, agent=None,
                    here=False, worktree=False, space=None, parent=None)
        a = {"id": 1, "title": "Sweep", "prompt": "Read the open pull requests", "space": "sp1"}
        automations.set_auto_fields(self.store, a, argparse.Namespace(**none, set=["review=off", "reviewer.model=opus"]))
        self.assertEqual(a["set"], {"review": "off", "reviewer.model": "opus"})
        with self.assertRaises(Exception):
            automations.set_auto_fields(self.store, a, argparse.Namespace(**none, set=["colour=red"]))
        automations.set_auto_fields(self.store, a, argparse.Namespace(**none, set=["reviewer.model="]))
        self.assertEqual(a["set"], {"review": "off"})
        self.store.new = lambda title, prompt, mode: self.store.data["tasks"].append(
            {"id": 2, "title": title, "prompt": prompt, "mode": mode, "state": "todo", "agents": []}) or self.store.data["tasks"][-1]
        for name, value in (("worker_argv", lambda s, t, space: ["claude"]), ("queue_reason", lambda s, t: None),
                            ("begin", lambda *a, **k: None)):
            self.patch(automations, name, value)
        t = automations.fire(self.store, a, "every")
        self.assertEqual(t["set"], {"review": "off"})

    def test_an_automation_refuses_here_from_a_linked_worktree(self):
        """#1446: a repo's schedules run in its main folder, so --here naming a linked worktree is refused
        instead of quietly running in the main checkout; auto show says where a --here schedule runs."""
        import argparse
        from shepherdr_task import automations, base
        wt = self.task["worktree"]
        self.store.loc.update(kind="repo", common=self.git(self.main, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        none = dict(title=None, prompt=None, prompt_file=None, every=None, on="ready", match=None, from_=None, agent=None,
                    space=None, parent=None, set=None)
        a = {"id": 1, "title": "Job", "prompt": "Sweep", "mode": "worktree"}
        with self.assertRaises(base.Fail) as e:
            automations.set_auto_fields(self.store, a, argparse.Namespace(**none, folder=wt, here=True, worktree=False))
        self.assertIn("linked worktree", str(e.exception))
        self.assertEqual(a["mode"], "worktree")  # nothing changed
        here = os.getcwd()
        os.chdir(wt)  # the same from inside it, with no --folder
        self.addCleanup(os.chdir, here)
        with self.assertRaises(base.Fail):
            automations.set_auto_fields(self.store, a, argparse.Namespace(**none, folder=None, here=True, worktree=False))
        # a worktree of its own per run from there is fine, and --here from the main folder
        automations.set_auto_fields(self.store, a, argparse.Namespace(**none, folder=wt, here=False, worktree=True))
        self.assertEqual(a["mode"], "worktree")
        automations.set_auto_fields(self.store, a, argparse.Namespace(**none, folder=self.main, here=True, worktree=False))
        self.assertEqual(a["mode"], "here")
        v = {"title": "Job", "trigger": "daily 09:47", "paused": False, "enabled": True, "ref": "SHEP-A1", "mode": "here", "folder": self.main}
        self.assertIn(f"runs in {self.main}", automations.auto_line(v))
        self.assertNotIn("runs in", automations.auto_line({**v, "mode": "worktree"}))

    def test_a_folder_task_that_changed_nothing_needs_no_review(self):
        """#744: a task in the folder itself, still on the commit it started at with nothing changed: nothing to review."""
        self.settings({"everywhere": {"tasks": {"review_rounds": 3}}})
        self.task.update(mode="here", worktree=None, review_gate=True, folder_start=self.git(self.main, "rev-parse", "HEAD"))
        self.assertIsNone(self.commands.review_refusal(self.store, self.task, None))
        with open(os.path.join(self.main, "a.txt"), "w") as f:
            f.write("x\n")
        self.git(self.main, "add", "a.txt")
        self.assertIn("isn't reviewed", self.commands.review_refusal(self.store, self.task, None))  # changed
        self.git(self.main, "commit", "-q", "-m", "a")
        self.assertIn("isn't reviewed", self.commands.review_refusal(self.store, self.task, None))  # committed

    def test_the_folder_trust_dialog_needs_you(self):
        """#755: Claude Code's folder-trust dialog (no status reported yet) is Needs you, not Working."""
        from shepherdr_task import agents, base
        screen = "Accessing workspace:\\n\\n Quick safety check: Is this a project you created or one you trust?\\n ❯ No, exit\\n   Yes, I trust this folder\\n"
        shown = [screen]
        self.patch(agents, "_startup_seen", {})
        self.patch(base, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, shown[0], ""))
        self.task.update(started=base.now() - 10000, agents=[{"address": "t1", "at": base.now() - 10000}])
        live = [{"address": "t1", "status": None, "turn": 0}]
        self.assertEqual(agents.task_status(self.task, live), ("needs", "asks", agents.REASONS["trust"]))
        agents._startup_seen.clear()
        shown[0] = "❯ "
        self.assertEqual(agents.task_status(self.task, live)[0], "working")  # just started, no dialog
        live[0]["status"] = "working"
        shown[0] = screen  # never read once it reports
        self.assertEqual(agents.task_status(self.task, live)[0], "working")

    def test_claude_codes_auto_mode_screen_needs_you(self):
        """dmalis/shepherdr#925: a worker stopped at turn 0 on Claude Code's Auto mode opt-in (the shared screens) is Needs
        you at once, in the menu's words (not "Agent hasn't started" a minute on, with a key line); only read."""
        import json
        from shepherdr_task import agents, base
        with open(os.path.join(os.path.dirname(__file__), "agent-menu-screens.json")) as f:
            screen = "\n".join(next(s["text"] for s in json.load(f)["screens"] if s["menu"] == "auto-mode"))
        reads = []
        self.patch(agents, "_startup_seen", {})
        self.patch(base, "run", lambda argv, **k: reads.append(argv) or subprocess.CompletedProcess(argv, 0, screen, ""))
        self.task.update(started=base.now() - 10000, agents=[{"address": "t1", "at": base.now() - 10000}])
        live = [{"address": "t1", "status": None, "turn": 0, "labels": {"shepherdr.agent": "claude"}}]
        why = "Waits on Claude Code's Auto mode screen"
        self.assertEqual(agents.startup_reason("claude", screen), why)
        self.assertEqual(agents.task_status(self.task, live), ("needs", "asks", why))
        self.assertEqual(agents.startup_asked(live, self.task), ("t1", why))
        self.assertLessEqual(len(why), 40)
        self.assertEqual({a[1] for a in reads}, {"read"}, "only read, never a key")
        # answered in its terminal: its prompt back
        agents._startup_seen.clear()
        screen = "● Auto mode is now your default.\n\n❯ "
        self.assertEqual(agents.task_status(self.task, live)[0], "working")

    def test_a_reviewers_trust_screen_is_named_as_its_own_from_the_first_sighting(self):
        """Feedback 6782222e63, 09c962e817: a Codex reviewer on its trust screen put its task under Needs you at once, but
        its words were its worker's status line ("Committed, starting review") for minutes, and its Assistant read the
        reviewer as running. The words name the reviewer's prompt, from the first read of its screen, whatever its
        worker's line says; the worker's own trust screen keeps the plain words."""
        from shepherdr_task import agents, base, output
        codex = ("  Folder access\n  /home/me/dev/shop\n\n  Trust this folder? Codex can read, edit, and run files here,\n"
                 "  subject to your permission settings.\n\n› 1. Trust and continue\n  2. Quit\n")
        self.patch(agents, "_startup_seen", {})
        self.patch(base, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, codex, ""))
        self.task.update(started=base.now() - 600_000, progress={"text": "Committed, starting review", "set": base.now() - 5000})
        worker = {"address": "t0", "status": {"state": "idle"}, "turn": 3, "foreground": {"name": "claude"},
                  "labels": {"shepherdr.role": "worker"}}
        rv = {"address": "t5", "parent": "t0", "status": None, "turn": 0, "created_ms": base.now() - 3000,
              "foreground": {"name": "codex"}, "labels": {"shepherdr.role": "reviewer", "shepherdr.agent": "codex"}}
        why = "Its reviewer asks to trust this folder"
        self.assertEqual(agents.task_status(self.task, [worker], [rv]), ("needs", "asks", why))

        class S:
            write, loc, prefix = False, {"folder": "/f"}, "X"
            key = ref = lambda self, t: "X-7"
        self.patch(output, "waiting_for", lambda s, t: [])
        self.patch(output, "waiting_ext", lambda t: [])
        v = output.view(S(), self.task, [worker], [rv])
        self.assertEqual((v["status"], v["needs"], v["why"]), ("needs", "asks", why), "never its worker's own line")
        # its worker's own trust screen: the plain words
        agents._startup_seen.clear()
        self.assertEqual(agents.task_status(self.task, [{**rv, "address": "t1", "labels": {"shepherdr.agent": "codex"}}]),
                         ("needs", "asks", agents.REASONS["trust"]))

    def test_a_reviewers_add_dir_trust_screen_is_a_trust_ask(self):
        """dmalis/shepherdr#62: Claude Code's --add-dir screen (a reviewer's templates folder) asks to trust a folder too."""
        from shepherdr_task import agents
        screen = (" Adding a new directory:\n /home/me/.config/herdr-core/templates\n"
                  " This session hasn't worked here before. Is this a directory you created or one you trust?\n"
                  " ❯ No, exit\n   Yes, add it\n")
        self.assertEqual(agents.startup_reason("claude", screen), agents.REASONS["trust"])
        # Codex 0.172's own trust screen, wrapped
        codex = ("  Folder access\n  /home/me/dev/shop\n\n  Trust this folder? Codex can read, edit, and run files here,\n"
                 "  subject to your permission settings.\n\n› 1. Trust and continue\n  2. Quit\n")
        self.assertEqual(agents.startup_reason("codex", codex), agents.REASONS["trust"])

    def test_codex_hooks_wait_for_the_person_before_the_first_turn(self):
        from shepherdr_task import agents, base
        screen = "  Hooks need review\n  1 hook is new or changed.\n\n› 1. Review hooks\n  2. Trust all and continue"
        self.patch(agents, "_startup_seen", {})
        self.patch(base, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, screen, ""))
        self.task.update(started=base.now() - 10000)
        live = [{"address": "t2", "status": None, "turn": 0, "labels": {"shepherdr.agent": "codex"}}]
        self.assertEqual(agents.task_status(self.task, live), ("needs", "asks", "Hooks need review"))
        live[0]["status"] = "working"
        self.assertEqual(agents.task_status(self.task, live)[0], "working")

    def test_an_agent_its_shell_holds_before_it_starts_needs_you(self):
        """dmalis/shepherdr#560 (upstream 1663): oh-my-zsh's update prompt held the agent before it ran, and its task read
        Working until the 20-minute stall notice. Now, STARTING_MS after its start with no status and no turn, it needs
        the person, with its screen's last line; nothing answers it."""
        from shepherdr_task import agents, base
        shown = ["Last login: Sat\n[oh-my-zsh] Would you like to update? [Y/n] \n\n"]
        reads = []
        self.patch(agents, "_startup_seen", {})
        self.patch(base, "run", lambda argv, **k: reads.append(argv) or subprocess.CompletedProcess(argv, 0, shown[0], ""))
        self.task.update(started=base.now() - 60_000, agents=[{"address": "t1", "at": base.now() - 60_000}])
        live = [{"address": "t1", "status": None, "turn": 0, "created_ms": base.now() - 60_000,
                 "foreground": {"name": "zsh", "argv": ["/usr/bin/zsh", "-ic", '"$@"; exec "$0" -i']}}]
        self.assertEqual(agents.task_status(self.task, live)[0], "working", "still starting")
        self.task.update(started=base.now() - 100_000, agents=[{"address": "t1", "at": base.now() - 100_000}])
        live[0]["created_ms"] = base.now() - 100_000
        why = "Agent hasn't started: [oh-my-zsh] Would you like to update? [Y/n]"
        self.assertEqual(agents.task_status(self.task, live), ("needs", "asks", why))
        self.assertEqual(agents.startup_asked(live, self.task), ("t1", why), "news keeps its address (trust_ask)")
        self.assertEqual({a[1] for a in reads}, {"read"}, "only read, never a key")
        # a terminal started later beside it (a switch) is still starting
        agents._startup_seen.clear()
        self.assertEqual(agents.task_status(self.task, [{**live[0], "created_ms": base.now() - 5000}])[0], "working")
        # fish keeps its agent behind it (#780): its screen tells
        agents._startup_seen.clear()
        fish = {**live[0], "foreground": {"name": "fish", "argv": ["fish", "-ic", "claude; exec fish -i"]}}
        self.assertEqual(agents.task_status(self.task, [fish]), ("needs", "asks", why))
        # its CLI runs, on a screen nobody here knows (the review's case): the same, with that screen's question
        agents._startup_seen.clear()
        shown[0] = "Allow external CLAUDE.md file imports?\n❯ 1. Yes\n  2. No\n\nEnter to confirm · Esc to exit\n"
        ran = {**live[0], "foreground": {"name": "claude", "argv": ["claude"]}}
        self.assertEqual(agents.task_status(self.task, [ran]),
                         ("needs", "asks", "Agent hasn't started: Allow external CLAUDE.md file imports?"))
        # a command of the person's shell start in front asking for input
        agents._startup_seen.clear()
        shown[0] = "Enter passphrase for key '/k/id_ed25519': "
        asking = {**live[0], "foreground": {"name": "ssh-add", "argv": ["ssh-add"]}}
        self.assertEqual(agents.task_status(self.task, [asking]),
                         ("needs", "asks", "Agent hasn't started: Enter passphrase for key '/k/id_ed25519':"))
        # a blank screen says so, its agent in front or not
        agents._startup_seen.clear()
        shown[0] = "\n\n"
        for k in (live[0], ran):
            self.assertEqual(agents.task_status(self.task, [k]), ("needs", "asks", "Agent hasn't started: its screen is blank"))
        # the space's "Before the agent starts" command still running: not yet
        agents._startup_seen.clear()
        shown[0] = "Before the agent starts, this space runs:\n  npm ci\n\nadded 1200 packages\n"
        self.assertEqual(agents.task_status(self.task, live)[0], "working")
        agents._startup_seen.clear()
        shown[0] = "[oh-my-zsh] Would you like to update? [Y/n] "
        setup = {**live[0], "foreground": {"name": "sh", "argv": ["sh", "-c", "…", "shepherdr-setup", "npm ci"]}}
        self.assertEqual(agents.task_status(self.task, [setup])[0], "working")
        # a reviewer held so shows on its task's card too, from its own start, while its worker works (the review's
        # case: its worker alone heard, and a busy worker may not read it); a helper never; once an agent reports, it began
        agents._startup_seen.clear()
        worker = {**live[0], "address": "t0", "status": {"state": "working"}}
        rv = {**live[0], "address": "t5", "labels": {"shepherdr.role": "reviewer"}}
        self.assertEqual(agents.task_status(self.task, [worker, rv]),
                         ("needs", "asks", "Its reviewer hasn't started: [oh-my-zsh] Would you like to update? [Y/n]"))
        self.assertEqual(agents.startup_asked([worker, rv], self.task)[0], "t5")
        agents._startup_seen.clear()
        self.assertEqual(agents.task_status(self.task, [worker, {**rv, "created_ms": base.now() - 30_000}])[0], "working")
        self.assertEqual(agents.task_status(self.task, [worker, {**rv, "created_ms": None}])[0], "working")
        self.assertEqual(agents.task_status(self.task, [worker, {**rv, "labels": {"shepherdr.role": "helper"}}])[0], "working")
        # the final check's case: Herdr's reviewer is its worker's helper, never among live (live_agents): it comes in
        # as helpers (task_agents), so the card's wait is written for it; given only live, nothing sees it
        agents._startup_seen.clear()
        shown[0] = "Allow external CLAUDE.md file imports?\n❯ 1. Yes\n  2. No\n\nEnter to confirm · Esc to exit\n"
        helper = {**rv, "parent": "t0", "foreground": {"name": "claude", "argv": ["claude"]}}
        why = "Its reviewer hasn't started: Allow external CLAUDE.md file imports?"
        self.assertEqual(agents.task_status(self.task, [worker], [helper]), ("needs", "asks", why))
        self.assertEqual(agents.task_status(self.task, [worker])[0], "working")
        # one that ended (its shell back in front) holds nothing
        gone = {**helper, "foreground": {"name": "zsh", "argv": ["zsh", "-i"]}}
        self.assertEqual(agents.task_status(self.task, [worker], [gone])[0], "working")
        self.assertEqual(agents.task_status(self.task, [{**live[0], "status": {"state": "working"}}])[0], "working")

    def test_task_agents_gives_its_workers_and_its_reviewers(self):
        """dmalis/shepherdr#560: the one way to a task's live agents with its reviewers (live_agents leaves its worker's
        helpers out), each as hc get gives it; news and list pass the helpers on to task_status."""
        from shepherdr_task import agents, news
        from cmdspace import commands
        ls = {"terminals": [{"address": "t0", "state": "live", "labels": {}},
                            {"address": "t5", "state": "live", "parent": "t0", "labels": {}},
                            {"address": "t6", "state": "finished", "labels": {}}]}
        got = {"t0": {"address": "t0", "state": "live", "status": {"state": "working"}},
               "t5": {"address": "t5", "state": "live", "parent": "t0", "labels": {"shepherdr.role": "reviewer"}}}
        self.patch(agents, "hc_json", lambda *a: ls if a[0] == "ls" else got.get(a[1]))
        workers, helpers = agents.task_agents("dev-shop#1")
        self.assertEqual([k["address"] for k in workers], ["t0"])
        self.assertEqual([k["address"] for k in helpers], ["t5"])
        self.assertEqual(workers[0]["status"], {"state": "working"}, "as hc get gives it")
        self.assertEqual([k["address"] for k in agents.live_agents("dev-shop#1")], ["t0"])
        import inspect
        for f in (news.news_pass, commands.cmd_list):
            self.assertIn("task_agents(", inspect.getsource(f))

    def test_low_priority_says_nothing_without_proc(self):
        """#755: no "oom_score_adj: No such file" line where /proc isn't (a Mac)."""
        from shepherdr_task import launch
        low = launch.LOW.replace("/proc/self/oom_score_adj", os.path.join(self.root, "none", "oom_score_adj"))
        p = subprocess.run(["sh", "-c", low, "shepherdr-low", "true"], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_low_priority_never_clamps_qos(self):
        """#1109: on a Mac a worker runs under nice alone, never taskpolicy's utility clamp (keys echoed 20-100x slower)."""
        from shepherdr_task import launch
        bin_ = os.path.join(self.root, "qosbin")
        os.makedirs(bin_, exist_ok=True)
        mark = os.path.join(self.root, "taskpolicy-ran")
        with open(os.path.join(bin_, "taskpolicy"), "w") as f:
            f.write('#!/bin/sh\ntouch %s\nshift 2\nexec "$@"\n' % mark)
        os.chmod(os.path.join(bin_, "taskpolicy"), 0o755)
        low = launch.LOW.replace("/proc/self/oom_score_adj", os.path.join(self.root, "none", "oom_score_adj"))
        p = subprocess.run(["sh", "-c", low, "shepherdr-low", "sh", "-c", "echo ran"], capture_output=True, text=True,
                           env={**os.environ, "PATH": bin_ + os.pathsep + os.environ["PATH"]})
        self.assertEqual(p.stdout.strip(), "ran")
        self.assertFalse(os.path.exists(mark))
        self.assertNotIn("taskpolicy", launch.LOW)

    def test_an_agent_under_fish_is_running(self):
        """#780: under fish the foreground stays `fish -ic "<agent>; exec fish -i"` while its agent works."""
        from shepherdr_task import agents
        fg = lambda *argv: {"address": "t1", "foreground": {"name": "fish", "argv": list(argv), "pid": 9}}
        self.assertTrue(agents.agent_running(fg("/usr/bin/fish", "-ic", "claude --model x; exec fish -i")))
        self.assertTrue(agents.agent_running(fg("fish", "-l", "--command", "claude; exec fish -i")))
        self.assertFalse(agents.agent_running(fg("fish", "-i")))  # exec'ed its own shell: the agent exited
        self.assertFalse(agents.agent_running(fg("bash")))
        self.assertTrue(agents.agent_running({"foreground": {"name": "claude", "argv": ["claude"]}}))


class ExpectedChecks(unittest.TestCase):
    """#1044: whether checks will come for a pull request, read from its repo's workflows at its head
    (a real throwaway git repo)."""

    def setUp(self):
        import shutil
        sys.path.insert(0, BIN)
        import shepherdr_task.github as github
        self.github = github
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.git = lambda *a: subprocess.run(["git", "-C", self.dir, "-c", "user.name=T", "-c", "user.email=t@example.com", *a],
                                             check=True, capture_output=True, text=True).stdout.strip()
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "base")

    def commit(self, files):
        for name, text in files.items():
            path = os.path.join(self.dir, ".github", "workflows", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "workflows")
        return self.git("rev-parse", "HEAD")

    def expect(self, sha, task=None):
        s = Store([])
        s.loc = {"folder": self.dir, "kind": "repo", "name": "app"}
        return self.github.expected_checks(s, task or {"pr": {}, "base": "main", "branch": "main"}, sha)

    def test_triggers(self):
        w = self.github.workflow_checks
        with open(os.path.join(ROOT, ".github", "workflows", "check.yml")) as f:
            self.assertEqual(w(f.read()), "yes")
        for text, want in (("on: pull_request", "yes"), ("on: [push, pull_request]", "yes"), ("on:\n  - push\n  - pull_request\n", "yes"),
                           ("on:\n  pull_request:\n    branches: [ main ]\n", "yes"),
                           ("on:\n  pull_request:\n    types: [opened, synchronize]\njobs:\n  a:\n    runs-on: x\n", "yes"),
                           ("'on':\n  pull_request_target:\n", "yes"),
                           ("on:\n  pull_request:\n    branches:\n      - develop\n", "maybe"),
                           ("on:\n  pull_request:\n    paths: ['src/**']\n", "maybe"),
                           ("on:\n  push:\n    branches: [main]\n  pull_request:\n    paths-ignore: [docs/**]\n", "maybe"),
                           ("on: [push]", "maybe"), ("on:\n  workflow_dispatch:\n  # pull_request: off for now\n", None),
                           ("on:\n  schedule:\n    - cron: '0 3 * * *'\n", None)):
            self.assertEqual(w(text), want, text)

    def test_read_at_its_head_and_kept_per_commit(self):
        self.assertIsNone(self.expect(self.git("rev-parse", "HEAD")))
        sha = self.commit({"docs.yml": "on:\n  workflow_dispatch:\n", "ci.yaml": "on:\n  pull_request:\n    branches: [main]\n"})
        task = {"pr": {"number": 1}, "base": "main", "branch": "main"}
        self.assertEqual(self.expect(sha, task), "yes")
        self.assertEqual(task["pr"]["expects"], {"sha": sha, "is": "yes"})
        # a commit not here yet (pushed elsewhere): its branch's workflows stand in
        self.assertEqual(self.expect("0" * 40), "yes")

    def test_a_workflow_switched_off_on_github_brings_no_checks(self):
        """#1558: a workflow disabled on GitHub never runs: its file doesn't count. One lookup per repo, kept a while;
        a lookup that fails keeps every file (the wait as before)."""
        from unittest import mock
        sha = self.commit({"ci.yml": "on: pull_request\n", "docs.yml": "on: [push]\n"})
        asked, answer = [], [True, ".github/workflows/ci.yml\tdisabled_manually\n.github/workflows/docs.yml\tactive", ""]
        # the workflows' lookup counted (layer 8 asks the repo's Actions switch too, answered here as unreadable)
        gh = lambda *a, cwd=None: (asked.append(a) if any("actions/workflows" in str(x) for x in a) else None) or tuple(answer)
        task = lambda: {"pr": {"number": 1, "repo": "o/r"}, "base": "main", "branch": "main"}
        clock = [10_000_000]
        with mock.patch.object(self.github, "gh", gh), mock.patch.object(self.github, "now", lambda: clock[0]), \
                mock.patch.dict(self.github._WORKFLOW_STATES, clear=True), mock.patch.dict(self.github._ACTIONS_ON, clear=True):
            self.assertEqual(self.expect(sha, task()), "maybe")  # only the push one is left
            self.assertEqual(self.expect(sha, task()), "maybe")
            self.assertEqual(len(asked), 1)  # asked once
            self.assertIn("repos/o/r/actions/workflows?per_page=100", asked[0])
            clock[0] += self.github.WORKFLOW_STATES_MS
            answer[:] = [False, "", "HTTP 403"]
            self.assertEqual(self.expect(sha, task()), "yes")  # couldn't ask: as before


class ReadyMergeGit(unittest.TestCase):
    """SHEP-231: ready, merge and git fixes (#1007, #1004, #988, #989, #1041, #1052, #1023), in TaskFlow's
    throwaway repo and store; hc and gh are never run."""
    setUp, patch, git, commit, args = TaskFlow.setUp, TaskFlow.patch, TaskFlow.git, TaskFlow.commit, TaskFlow.args

    def patch_new(self, mod, name, value):
        """A name the fix adds (create: so the same test runs against the code before it)."""
        p = self.mock.patch.object(mod, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)

    def remote(self):
        remote = os.path.join(self.root, "remote.git")
        self.git(self.root, "init", "-q", "--bare", remote)
        self.git(self.main, "remote", "add", "origin", remote)
        return remote

    def test_ready_pushes_without_holding_the_task_list(self):
        """#1007: while ready's push runs the repo's pre-push hook, the task list's lock is free, and what another
        command saved meanwhile (a status line) is kept."""
        import shepherdr_task.github as github
        import shepherdr_task.store as store
        tasks = os.path.join(self.root, "tasks")
        self.patch(store, "STORE", tasks)
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        seen = os.path.join(self.root, "seen")
        hook = os.path.join(self.root, "hook.py")
        with open(hook, "w") as f:
            f.write("import fcntl, glob, json, os, sys\n"
                    "tasks, seen = sys.argv[1], sys.argv[2]\n"
                    "lock = open(glob.glob(os.path.join(tasks, '.*.lock'))[0], 'a')\n"
                    "try:\n"
                    "    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                    "except OSError:\n"
                    "    open(seen, 'w').write('held')\n"
                    "    sys.exit(0)\n"
                    "p = [x for x in glob.glob(os.path.join(tasks, '*.json'))][0]\n"
                    "d = json.load(open(p))\n"
                    "d['tasks'][0]['progress'] = {'text': 'said by another command'}\n"
                    "json.dump(d, open(p, 'w'))\n"
                    "open(seen, 'w').write('free')\n")
        hooks = os.path.join(self.main, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        with open(os.path.join(hooks, "pre-push"), "w") as f:
            f.write(f"#!/bin/sh\n{sys.executable} {hook} {tasks} {seen}\nexit 0\n")
        os.chmod(os.path.join(hooks, "pre-push"), 0o755)
        self.patch(github, "gh", lambda *a, **k: (True, "https://github.com/o/r/pull/7", "") if a[:2] == ("pr", "create") else (True, "[]", ""))
        loc = {"folder": self.main, "kind": "repo", "name": "repo", "common": os.path.join(self.main, ".git")}
        with store.Store(loc) as s:
            s.data["tasks"] = [dict(self.task, id=1)]
            s.data["next"] = 2
            s.dirty = True
        with store.Store(loc) as s:
            t = s.find("1")
            self.assertEqual(github.pr_open(s, t, "o/r")["number"], 7)
        with open(seen) as f:
            self.assertEqual(f.read(), "free")
        with store.Store(loc, write=False) as s:
            t = s.find("1")
            self.assertEqual((t["pr"]["number"], t["progress"]["text"]), (7, "said by another command"))

    def test_a_change_made_without_dirty_survives_released(self):
        """#1489: a field set without `dirty` (ready's head) was dropped when released() read the list again."""
        import shepherdr_task.store as store
        self.patch(store, "STORE", os.path.join(self.root, "tasks"))
        loc = {"folder": self.main, "kind": "repo", "name": "repo", "common": os.path.join(self.main, ".git")}
        with store.Store(loc) as s:
            s.data["tasks"] = [dict(self.task, id=1)]
            s.dirty = True
        with store.Store(loc) as s:
            t = s.find("1")
            t["head"] = "abc"
            with s.released():
                pass
            self.assertEqual(t["head"], "abc")
            t["summary"] = "after"
        with store.Store(loc, write=False) as s:
            self.assertEqual((s.find("1")["head"], s.find("1")["summary"]), ("abc", "after"))

    def ready_on_disk(self, rounds):
        """A worktree task with review on (`rounds` at first) on a real list on disk, ready's GitHub steps stubbed;
        its base has a remote, so ready's collision check fetches with the list let go (released())."""
        import shepherdr_task.store as store
        self.patch(store, "STORE", os.path.join(self.root, "tasks"))
        self.patch(self.commands, "open_store", store.open_store)
        self.patch(self.commands, "review_limits", lambda s, t: (True, rounds + int(t.get("review_rounds_added") or 0)))
        self.patch(self.commands, "caller_labels", lambda: {})
        self.patch(self.commands, "workers", lambda s, t: [])
        for name in ("pr_words", "refresh_sessions", "watch_main", "update_main"):
            self.patch(self.commands, name, lambda *a, **k: None)
        self.patch(self.commands, "finalize", lambda s, t: (t.update(state="ready"), setattr(s, "dirty", True), "ready")[2])
        self.patch(self.commands, "already_merged", lambda s, t: None)
        self.patch(self.commands, "find_proof", lambda s, t, proof: None)
        self.remote()
        self.git(self.main, "push", "-q", "origin", "main")
        loc = {"folder": self.main, "kind": "repo", "name": "repo", "common": os.path.join(self.main, ".git")}
        with store.Store(loc) as s:
            s.data["tasks"] = [dict(self.task, id=1, review_gate=True)]
            s.dirty = True
            prefix = s.prefix
        return loc, f"{prefix}-1"

    def ready_args(self, ref, **kw):
        return self.args(id=ref, folder=self.main, summary="Done.", details=None, proof=None, agents_md=None, pr=None,
                         nothing=False, told=None, **kw)

    def reviewed_args(self, ref, commit):
        return self.args(id=ref, folder=self.main, report="no findings", commit=commit)

    def test_ready_keeps_its_head_and_takes_two_rounds_on_one_commit(self):
        """#1488, #1489: ready set the task's head, its fetch let the list go and read it again, and the head was lost:
        two rounds recorded on HEAD were refused ("isn't reviewed"), and a task taken back to work by a chat message
        never came back to Ready (settle_back() needs that head)."""
        import shepherdr_task.store as store
        loc, ref = self.ready_on_disk(rounds=2)
        wt = self.task["worktree"]
        a = self.commit(wt, "work", "a.txt")
        self.commands.cmd_reviewed(self.reviewed_args(ref, a))
        b = self.commit(wt, "fix round 1's majors", "a.txt")
        import shepherdr_task.github as github

        def tick():   # the tick saw the branch's newest commit first: ready's own_work flags nothing
            with store.Store(loc) as s:
                github.own_work(s, s.find(ref))
        tick()
        with self.assertRaises(self.commands.Fail):
            self.commands.cmd_ready(self.ready_args(ref))   # its fix isn't reviewed, a round left
        self.commands.cmd_reviewed(self.reviewed_args(ref, b))
        self.commands.cmd_review_more(self.args(id=ref, folder=self.main))  # the person asked for one more
        self.assertIn("may now use 3 review rounds (was 2, 2 used)", self.said[-1])
        self.commands.cmd_reviewed(self.reviewed_args(ref, b))  # a third round, on the same commit
        tick()
        self.commands.cmd_ready(self.ready_args(ref))
        with store.Store(loc, write=False) as s:
            t = s.find(ref)
            self.assertEqual((t["state"], t["head"]), ("ready", b))
            self.assertEqual([r["head"] for r in t["reviews"]], [a, b, b])
            self.assertEqual(t["review_rounds_added"], 1)

    def test_review_more_says_when_the_round_did_not_stick(self):
        """#1494: review-more said nothing while the round wasn't there after; now it reads the list back."""
        import shepherdr_task.store as store
        loc, ref = self.ready_on_disk(rounds=1)
        self.commands.cmd_reviewed(self.reviewed_args(ref, self.commit(self.task["worktree"], "work", "a.txt")))
        real = store.Store.save
        self.patch(store.Store, "save", lambda s: None)
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.cmd_review_more(self.args(id=ref, folder=self.main))
        self.assertIn("still has 1 review rounds after adding one", str(e.exception))
        self.patch(store.Store, "save", real)
        self.commands.cmd_review_more(self.args(id=ref, folder=self.main))
        self.assertIn("(was 1, 1 used)", self.said[-1])

    def test_a_second_ready_updates_the_pull_request_description(self):
        """#1004: the open pull request Herdr opened gets this ready's details; one a person wrote is left alone."""
        import shepherdr_task.github as github
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        self.task.update(pr={"number": 7, "url": "u", "repo": "o/r"}, details="- The second round's fix")
        body = ["Task: SHEP-1\n\n## Details\n\n- The first round"]
        asked = []

        def gh(*a, **k):
            asked.append(a)
            if a[:2] == ("pr", "view") and "body" in a:
                return True, body[0], ""
            return (True, "OPEN", "") if a[:2] == ("pr", "view") else (True, "[]", "")
        self.patch(github, "gh", gh)
        github.pr_open(self.store, self.task, "o/r", "Fixed after review")
        edit = [a for a in asked if a[:2] == ("pr", "edit")]
        self.assertEqual(len(edit), 1)
        self.assertIn("- The second round's fix", edit[0][edit[0].index("--body") + 1])
        self.assertIn("Fixed after review", edit[0][edit[0].index("--body") + 1])
        asked.clear()
        body[0] = "My own words on this change"
        github.pr_open(self.store, self.task, "o/r", "Fixed after review")
        self.assertEqual([a for a in asked if a[:2] == ("pr", "edit")], [])

    def own_commit(self):
        from shepherdr_task import github
        self.patch(github, "live_agents", lambda key: [])
        self.patch(github, "live_helpers", lambda key: [])
        tip = self.commit(self.task["worktree"], "work", "a.txt")
        self.task.update(state="ready", head=tip)
        github.own_work(self.store, self.task)  # as ready records it
        return tip

    def test_accept_merges_the_open_pull_request_not_here(self):
        """#988: no pull request on record, its agent opened one: Accept merges that one on GitHub, the base here untouched."""
        import shepherdr_task.github as github
        tip = self.own_commit()
        base = self.git(self.main, "rev-parse", "main")
        self.patch(self.commands, "github", lambda s: "o/r")
        self.patch(github, "gh", lambda *a, **k: (True, json.dumps([{"number": 12, "url": "https://github.com/o/r/pull/12",
                                                                        "isCrossRepository": False, "baseRefName": "main",
                                                                        "headRefOid": tip}]), "") if a[:2] == ("pr", "list") else (True, "", ""))
        merged = []
        self.patch(self.commands, "merge_now", lambda s, t, **k: merged.append(t["pr"]["number"]))
        self.commands.cmd_accept(self.args())
        self.assertEqual(merged, [12])
        self.assertEqual(self.git(self.main, "rev-parse", "main"), base)

    def test_accept_never_merges_here_when_github_cant_be_asked(self):
        """#988: a repo on GitHub that gh couldn't reach just now: nothing merged here; a pull request behind the tip: refused too."""
        import shepherdr_task.github as github
        self.own_commit()
        base = self.git(self.main, "rev-parse", "main")
        self.patch(self.commands, "github", lambda s: None)
        self.patch_new(self.commands, "github_unreachable", lambda s: "HTTP 502")
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.cmd_accept(self.args())
        self.assertIn("HTTP 502", str(e.exception))
        self.patch(self.commands, "github", lambda s: "o/r")
        self.patch(github, "gh", lambda *a, **k: (True, json.dumps([{"number": 12, "url": "u", "isCrossRepository": False,
                                                                        "baseRefName": "main", "headRefOid": "0" * 40}]), ""))
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.cmd_accept(self.args())
        self.assertIn("#12", str(e.exception))
        self.assertEqual(self.git(self.main, "rev-parse", "main"), base)
        self.assertNotIn("pr", self.task)

    def test_github_down_is_not_remembered_as_no_github(self):
        """#988: gh failing on a repo whose remote is on GitHub isn't kept for an hour as "merge locally"."""
        import shepherdr_task.github as github
        self.git(self.main, "remote", "add", "origin", "git@github.com:o/r.git")
        self.store.data = {"tasks": [self.task]}
        self.store.loc["kind"] = "repo"
        self.patch(github.shutil, "which", lambda x: "/usr/bin/gh")
        self.patch(github, "gh", lambda *a, **k: (False, "", "error connecting to api.github.com"))
        self.assertIsNone(github.github(self.store))
        self.assertNotIn("github", self.store.data)
        self.assertIn("api.github.com", github.github_unreachable(self.store))
        # ready then says it couldn't open its pull request, never Ready as if merged here.
        self.store.data["tasks"] = [self.task]
        self.patch(self.commands, "github", github.github)
        self.patch(self.commands, "merge_policy", lambda s, t: "ask")
        msg = self.commands.finalize(self.store, self.task)
        self.assertIn("Couldn't reach GitHub", msg)
        self.assertIn("Couldn't reach GitHub", self.task["attention"])
        # gh never signed in here: no GitHub for tasks (they merge locally), as before.
        self.patch(github, "gh", lambda *a, **k: (False, "", "To get started with GitHub CLI, please run:  gh auth login"))
        self.assertIsNone(github.github(self.store))
        self.assertEqual(self.store.data["github"]["repo"], None)

    def test_a_reopened_task_merged_here_stays_open(self):
        """#989: reopened after its work merged here: the tick doesn't mark it done again under its fix."""
        from shepherdr_task import tick
        self.own_commit()
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.task["state"] = "done"
        self.task["merged"] = True
        self.patch(self.commands, "unarchive", lambda *a: None)
        self.commands.cmd_state(self.args(), "reopen")
        self.assertEqual(self.task["state"], "running")
        self.patch(tick, "live_agents", lambda key: [])
        done = []
        self.patch(tick, "finish", lambda s, t, *a, **k: done.append(t["id"]))
        tick.facts(self.store, self.task, {"done": [], "attention": []})
        self.assertEqual(done, [])
        self.task.pop("kept_open")  # as before #989: done at once
        tick.facts(self.store, self.task, {"done": [], "attention": []})
        self.assertEqual(done, [1])

    def test_a_merge_queue_timeout_is_queued_again_once(self):
        """#1041: removed from the merge queue for checks_timed_out: queued again once by itself; a second time at
        the same commit needs the person; queued again by hand, its attention goes."""
        from shepherdr_task import tick, base
        self.task.update(state="ready", pr={"number": 7, "url": "u", "repo": "o/r"}, merge_queued=base.now() - 10 * 60000)
        q = {"in": False, "auto": False, "reason": "CHECKS_TIMED_OUT", "state": "OPEN"}
        self.patch(tick, "queue_entry", lambda t: dict(q))
        merged = []
        self.patch_new(tick, "queue_merge", lambda t, head, *a, **k: (merged.append(head), (True, ""))[1])
        v = {"state": "OPEN", "headRefOid": "abc", "mergeable": "MERGEABLE", "statusCheckRollup": []}
        report = {"attention": []}
        tick.queue_pass(self.store, self.task, v, report)
        self.assertEqual((merged, self.task.get("attention"), bool(self.task.get("merge_queued"))), (["abc"], None, True))
        self.task["merge_queued"] = base.now() - 10 * 60000
        tick.queue_pass(self.store, self.task, v, report)
        self.assertEqual(merged, ["abc"])
        self.assertEqual(self.task["attention"], "GitHub's merge queue removed it: CHECKS_TIMED_OUT.")
        q["in"] = True  # the person queued it again
        tick.back_in_queue(self.store, self.task, report)
        self.assertNotIn("attention", self.task)
        self.assertTrue(self.task.get("merge_queued"))
        # A failed check there is never queued again.
        self.task.update(merge_queued=base.now() - 10 * 60000, requeued=None)
        q.update({"in": False, "reason": "FAILED_CHECKS"})
        tick.queue_pass(self.store, self.task, v, report)
        self.assertEqual(merged, ["abc"])
        self.assertTrue(self.task["attention"].endswith("FAILED_CHECKS."))

    def test_add_refuses_a_repo_set_to_bare_by_mistake(self):
        """#1052: core.bare = true in a checked-out repo: add says so instead of quietly working in the folder."""
        from shepherdr_task import store
        self.git(self.main, "config", "core.bare", "true")
        self.store.loc.update(folder=self.main, kind="folder")
        args = self.args(title="Next", prompt="x", prompt_file=None, here=False, worktree=False, space=None, base=None,
                         branch=None, after=None, at=None, **{"in": None})
        self.patch(self.commands, "scheduled_at", lambda a: None)
        self.store.new = lambda title, prompt, mode: (_ for _ in ()).throw(AssertionError(f"added, in mode {mode!r}"))
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.cmd_add(args)
        self.assertIn("core.bare", str(e.exception))
        self.assertEqual(len(self.store.data["tasks"]), 1)
        self.git(self.main, "config", "core.bare", "false")
        self.assertIsNone(store.bare_by_mistake(self.main))
        real = os.path.join(self.root, "real.git")
        self.git(self.root, "init", "-q", "--bare", real)
        self.assertIsNone(store.bare_by_mistake(real))  # a real bare repo isn't a mistake

    def test_a_start_reuses_its_registered_worktree(self):
        """#1023: the task lost its worktree fields while its worktree stayed, switched by its agent to another branch:
        it starts there again, on that branch, never "already exists"."""
        from shepherdr_task import launch
        wts = os.path.join(self.root, "worktrees")
        self.patch(launch, "settings_for", lambda s, space=None: {"tasks": {"worktree_root": wts}})
        path = os.path.join(wts, "repo", "task-flow")
        self.git(self.main, "worktree", "add", "-q", "-b", "task/flow-old", path, "main")
        self.commit(path, "work", "a.txt")
        self.git(path, "switch", "-q", "-c", "task/1-flow-reland")
        t = {"id": 1, "title": "Flow", "state": "running", "mode": "worktree", "agents": []}
        self.store.data["tasks"] = [t]
        self.assertEqual(launch.folder_for(self.store, t), path)
        self.assertEqual((t["worktree"], t["branch"], t["base"]), (path, "task/1-flow-reland", "main"))
        self.assertEqual(t["start"], self.git(self.main, "rev-parse", "main"))
        # #1029, Codex 5: a checkout found where this task's would go isn't made its own (a person's, on a branch of
        # a like name, could sit there): it keeps the mark only when the task already named that folder
        self.assertNotIn("worktree_made", t)
        self.assertNotIn("worktree_own", t)
        own = launch.own_mark(path)
        t2 = {"id": 1, "title": "Flow", "state": "running", "mode": "worktree", "agents": [], "worktree_made": path,
              "worktree_own": own}
        self.store.data["tasks"] = [t2]
        launch.folder_for(self.store, t2)
        self.assertEqual((t2["worktree_made"], t2["worktree_own"]), (path, own))
        # Codex 6: a record an older reuse wrote (worktree_made only) is no proof for the boundary: it never gains
        # worktree_own here, so a required boundary refuses its start until the owner confirms it
        t3 = {"id": 1, "title": "Flow", "state": "running", "mode": "worktree", "agents": [], "worktree": path,
              "worktree_made": path}
        self.store.data["tasks"] = [t3]
        self.assertEqual(launch.folder_for(self.store, t3), path)
        self.assertNotIn("worktree_own", t3)


    def test_a_detached_folder_gives_no_base(self):
        """#1533: the folder on a detached commit: a worktree task with no base of its own is refused at add and at
        start (its pull request couldn't open); one with --base starts; ready adopts the open pull request of a task
        that already took a commit as its base, and takes that pull request's base."""
        from shepherdr_task import github, launch
        wts = os.path.join(self.root, "worktrees")
        self.patch(launch, "settings_for", lambda s, space=None: {"tasks": {"worktree_root": wts}})
        self.git(self.main, "checkout", "-q", "--detach")
        t = {"id": 2, "title": "Flow", "state": "todo", "mode": "worktree", "agents": []}
        self.store.data["tasks"] = list(self.store.data["tasks"]) + [t]
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.detached_refusal(self.store, t)  # cmd_add's check
        self.assertIn("detached commit", str(e.exception))
        self.assertIsNone(self.commands.detached_refusal(self.store, {**t, "base": "main"}))
        with self.assertRaises(launch.Fail) as e:
            launch.folder_for(self.store, t)
        self.assertIn("--base <branch>", str(e.exception))
        t.update(base="main", base_set=True)
        self.assertEqual(launch.folder_for(self.store, t), t["worktree"])
        self.assertEqual(t["base"], "main")
        # started before this fix: its base a commit. Its agent's open pull request into main is taken, base too.
        tip = self.git(t["worktree"], "rev-parse", "HEAD")
        t.update(base=self.git(self.main, "rev-parse", "HEAD"), base_set=False)
        listed = [{"number": 9, "url": "u", "isCrossRepository": False, "baseRefName": "main", "headRefOid": tip}]
        self.patch(github, "gh", lambda *a, cwd=None: (True, json.dumps(listed), ""))
        self.assertEqual(github.pr_adopt(t, "o/r")["number"], 9)
        self.assertEqual(t["base"], "main")
        t.pop("pr")
        t["base"] = self.git(self.main, "rev-parse", "HEAD")
        self.patch(github, "gh", lambda *a, cwd=None: (True, "[]", ""))
        self.patch(github, "pr_push", lambda s, task, repo: None)
        self.patch(github, "pr_merged", lambda task, repo: None)
        with self.assertRaises(github.Fail) as e:
            github.pr_open(self.store, t, "o/r")
        self.assertIn("not a branch", str(e.exception))

    def test_a_like_named_branch_never_takes_another_tasks_worktree(self):
        """#1108: feature/a and feature-a make the same folder name: the second task gets its own worktree, never the
        first task's checkout."""
        from shepherdr_task import launch
        wts = os.path.join(self.root, "worktrees")
        self.patch(launch, "settings_for", lambda s, space=None: {"tasks": {"worktree_root": wts}})
        self.patch(launch, "fresh_start", lambda main, base: base)
        a = {"id": 1, "title": "A", "state": "running", "mode": "worktree", "agents": []}
        b = {"id": 2, "title": "B", "state": "running", "mode": "worktree", "agents": []}
        self.store.data["tasks"] = [a, b]
        names = {1: "feature/a", 2: "feature-a"}
        self.patch(launch, "branch_for", lambda s, t: names[t["id"]])
        first = launch.folder_for(self.store, a)
        second = launch.folder_for(self.store, b)
        self.assertNotEqual(first, second)
        self.assertEqual((a["branch"], b["branch"]), ("feature/a", "feature-a"))
        self.assertEqual(self.git(second, "rev-parse", "--abbrev-ref", "HEAD"), "feature-a")
        self.assertEqual(self.git(first, "rev-parse", "--abbrev-ref", "HEAD"), "feature/a")


class Systemic(unittest.TestCase):
    """SHEP-270 (#1195, #1174): one failing check behind several tasks (a red base, or one check failing
    merge-queue groups for several pull requests): the Assistant hears once, the tasks' fix requests wait
    until the base is green again, and a pull request dropped only because its group failed goes back in
    the queue once. GitHub is faked; gh and hc never run."""
    setUp_flow, patch, git, commit = TaskFlow.setUp, TaskFlow.patch, TaskFlow.git, TaskFlow.commit

    def setUp(self):
        self.setUp_flow()
        self.task.setdefault("set", {})["proof"] = "off"  # SD-576: not about Proof (on, none yet: it holds)
        from shepherdr_task import systemic, tick, ghnews, github
        self.systemic, self.tick, self.ghnews = systemic, tick, ghnews
        self.clock = [100_000_000]
        for mod in (systemic, tick, ghnews, github):
            self.patch(mod, "now", lambda: self.clock[0])
        self.groups = []      # merge-group runs: (sha, prs, failed checks)
        self.queue = {}       # pr number -> {"state", "in"}
        self.base = {"head": "m1", "red": None, "checks": []}
        self.merges, self.sent = [], []

        def gh(*a, **k):
            if a[:2] == ("run", "list"):
                return True, json.dumps([{"headBranch": f"gh-readonly-queue/main/pr-{prs[-1]}-x", "headSha": sha,
                                          "status": "completed", "conclusion": "failure", "workflowName": "Check",
                                          "createdAt": "2026-11-21T10:00:00Z"} for sha, prs, _ in self.groups]), ""
            if a[0] == "api" and "/compare/" in a[1]:
                sha = a[1].rsplit("...", 1)[1]
                prs = next(p for s, p, _ in self.groups if s == sha)
                return True, json.dumps([f"Work {n} (#{n})" for n in prs]), ""
            if a[:2] == ("api", "graphql"):
                return True, json.dumps({"data": {"repository": {f"p{n}": {"state": q["state"], "isInMergeQueue": q["in"],
                                                                            "autoMergeRequest": None} for n, q in self.queue.items()}}}), ""
            return False, "", "unexpected"
        self.patch(systemic, "gh", gh)
        self.patch(systemic, "check_rows", lambda repo, sha: ([{"name": c, "conclusion": "FAILURE"} for s, _, cs in self.groups
                                                               if s == sha for c in cs] or
                                                              [{"name": c, "conclusion": "FAILURE"} for c in self.base["checks"]], True))
        self.patch(systemic, "base_history", lambda repo, base: (
            [self.base["head"], "m0"],
            [{"headSha": self.base["red"] or self.base["head"], "status": "completed",
              "conclusion": "failure" if self.base["red"] else "success", "url": "u", "workflowName": "Check"}]))
        self.patch(systemic, "queue_merge", lambda t, head, *a, **k: (self.merges.append((t["id"], head)), (True, ""))[1])
        self.patch(systemic, "coordinator_in", lambda space: "coord" if space else None)
        self.patch(systemic, "news_send", lambda to, text: self.sent.append(text) or True)
        self.patch(systemic, "queue_entry", lambda t: {"in": False, "auto": False, "state": "OPEN"})
        self.task.update(state="ready", space="sp1", pr={"number": 7, "url": "u7", "repo": "o/r"})

    def other(self, i, n):
        t = {"id": i, "title": f"Task {i}", "state": "ready", "mode": "worktree", "worktree": "/nowhere", "branch": f"task/{i}",
             "base": "main", "space": "sp1", "agents": [], "pr": {"number": n, "url": f"u{n}", "repo": "o/r"},
             "set": {"proof": "off"}}   # SD-576: not about Proof (on, none yet: it holds)
        self.store.data["tasks"].append(t)
        return t

    def drop(self, t, head="abc", checks=()):
        """GitHub's merge queue just dropped t's pull request for failed checks."""
        self.patch(self.tick, "queue_entry", lambda t: {"in": False, "auto": False, "reason": "FAILED_CHECKS", "state": "OPEN"})
        t["merge_queued"] = self.clock[0] - 10 * 60000
        report = {"attention": []}
        v = {"state": "OPEN", "headRefOid": head, "mergeable": "MERGEABLE", "statusCheckRollup": list(checks)}
        self.tick.queue_pass(self.store, t, v, report)
        return report

    def test_a_pull_request_dropped_with_its_group_goes_back_once(self):
        """#1174: #3 failed the group it shared with #7; #7's own checks pass: queued again once, no Needs you."""
        self.groups = [("g1", [3, 7], ["unit"])]
        self.queue = {3: {"state": "OPEN", "in": False}}
        report = self.drop(self.task)
        self.assertEqual((self.merges, self.task.get("attention"), report.get("requeued")), ([(1, "abc")], None, ["SHEP-1"]))
        self.assertTrue(self.task.get("merge_queued"))
        # Dropped again at the same commit: its own doing now, Needs you.
        self.drop(self.task)
        self.assertEqual(len(self.merges), 1)
        self.assertTrue(self.task["attention"].startswith("GitHub's merge queue removed it"))

    def test_a_requeue_the_guard_holds_on_running_checks_waits_and_is_never_refused(self):
        """dmalis/shepherdr#411: another pull request failed its group, and a check red at #7's head before runs again:
        the guard holds the requeue only while it runs. No Needs you, no refusal at this commit: it merges by itself
        once that check passes (Merge once checks pass)."""
        import shepherdr_task.systemic as systemic
        self.groups = [("g1", [3, 7], ["unit"])]
        self.queue = {3: {"state": "OPEN", "in": False}}
        self.patch(systemic, "queue_merge", lambda t, head, *a, **k: (False, "Checks are still running."))
        report = self.drop(self.task)
        self.assertEqual((self.task.get("attention"), self.task.get("queue_out"), self.task.get("auto_merge"), report.get("requeued")),
                         (None, None, "checks", None))

    def test_the_one_ahead_merged_so_the_failure_is_its_own(self):
        """The other pull request in its group merged (its own group passed): #7 broke its group: Needs you."""
        self.groups = [("g1", [3, 7], ["unit"])]
        self.queue = {3: {"state": "MERGED", "in": False}}
        self.drop(self.task)
        self.assertEqual(self.merges, [])
        self.assertEqual(self.task["attention"], "GitHub's merge queue removed it: FAILED_CHECKS.")
        self.assertEqual(self.task["queue_fail"]["checks"], ["unit"])

    def test_one_check_failing_several_groups_is_one_systemic_event(self):
        """#1215's night: one check fails the groups of #7, then #8 and #9, each alone: one systemic news naming the
        check and the tasks, no Needs you; once main moved on and isn't red, each goes back in the queue once."""
        self.groups = [("g1", [7], ["help-corpus"])]
        self.drop(self.task)
        self.assertTrue(self.task["attention"].startswith("GitHub's merge queue removed it"))  # one failure: its own, so far
        t8, t9 = self.other(2, 8), self.other(3, 9)
        self.groups.append(("g2", [8], ["help-corpus"]))
        self.drop(t8, head="h8")
        self.groups.append(("g3", [9], ["help-corpus"]))
        self.drop(t9, head="h9")
        for t in (self.task, t8, t9):
            self.assertNotIn("attention", t)
            self.assertIn("base_hold", t)
        report = {}
        self.tick.systemic_pass(self.store, report)
        self.assertEqual(self.sent, [])  # settles first, so the rest join
        self.clock[0] += 2 * 60000
        self.tick.systemic_pass(self.store, report)
        self.tick.systemic_pass(self.store, report)
        self.assertEqual(len(self.sent), 1)
        news = self.sent[0]
        self.assertTrue(news.startswith('<shepherdr-news event="systemic" branch="main">'))
        for words in ('"help-corpus"', "SHEP-1", "SHEP-2", "SHEP-3", "#7, #8, #9"):
            self.assertIn(words, news)
        # main moved on (a group passed and merged), not red: the three go back in the queue, once.
        self.base["head"] = "m2"
        self.clock[0] += 3 * 60000
        self.tick.systemic_pass(self.store, report)
        self.assertEqual(sorted(self.merges), [(1, "abc"), (2, "h8"), (3, "h9")])
        self.assertIn('event="systemic-over"', self.sent[1])
        self.assertNotIn("hold", self.store.data["systemic"]["main"])
        self.assertFalse(any(t.get("base_hold") for t in self.store.data["tasks"]))

    def test_main_red_holds_the_failing_check_news_and_needs_you(self):
        """#1195 1: main is red on the same test: the task's failing check neither goes to its agent nor makes it
        Needs you; once main is green, it does."""
        from shepherdr_task import ghnews
        self.base.update(red="m1", checks=["unit"])
        failing = [{"name": "unit", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "d"}]
        v = {"state": "OPEN", "headRefOid": "abc", "mergeable": "MERGEABLE", "statusCheckRollup": failing}
        self.patch(ghnews, "resting", lambda s, t: {"address": "t1"})
        self.patch(ghnews, "pr_comments", lambda repo, n: [])
        self.patch(ghnews, "log_tail", lambda repo, rid: None)
        self.task["ready_at"] = 1
        ghnews.pr_news(self.store, self.task, v, {})
        self.assertNotIn("news", self.task["pr"])
        self.assertTrue(ghnews.held_by_base(self.store, self.task, v))
        self.assertIn("base_hold", self.task)
        # A check main doesn't fail is the task's own: news as before.
        own = failing + [{"name": "lint", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "d2"}]
        self.assertFalse(ghnews.held_by_base(self.store, self.task, {**v, "statusCheckRollup": own}))
        # Green again: let go, and the failure (if still there) reaches its agent.
        self.base.update(red=None, checks=[], head="m2")
        self.clock[0] += 3 * 60000
        self.tick.systemic_pass(self.store, {})
        self.assertNotIn("base_hold", self.task)
        self.assertEqual(self.merges, [])  # never dropped from a queue: nothing to queue again
        self.clock[0] += 3 * 60000
        ghnews.pr_news(self.store, self.task, v, {})
        self.assertIn('Check "unit" failed', self.task["pr"]["news"]["text"])

    def test_a_hold_runs_out(self):
        """Main stays red for hours: the hold lets go anyway, a dropped pull request then Needs you."""
        self.base.update(red="m1", checks=["unit"])
        self.groups = [("g1", [7], ["unit"])]
        self.drop(self.task)
        self.assertIn("base_hold", self.task)
        self.assertNotIn("attention", self.task)
        self.clock[0] += 7 * 3600000
        self.tick.systemic_pass(self.store, {})
        self.assertEqual(self.merges, [])
        self.assertTrue(self.task["attention"].startswith("GitHub's merge queue removed it"))

    def test_its_own_failed_group_is_never_queued_again_as_it_is(self):
        """#1174: #7 failed its own merge group (the one ahead merged): an Accept doesn't queue it again at that commit,
        and its agent hears to merge main in; a new commit can go in again."""
        from shepherdr_task import ghnews
        self.groups = [("g1", [3, 7], ["unit"])]
        self.queue = {3: {"state": "MERGED", "in": False}}
        self.drop(self.task)
        self.assertEqual(self.task["queue_out"]["head"], "abc")
        # Its agent hears it, once: merge main in, don't queue it.
        self.patch(ghnews, "resting", lambda s, t: {"address": "t1"})
        self.patch(ghnews, "pr_comments", lambda repo, n: [])
        self.task["ready_at"] = 1
        v = {"state": "OPEN", "headRefOid": "abc", "mergeable": "MERGEABLE",
             "statusCheckRollup": [{"name": "unit", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        ghnews.pr_news(self.store, self.task, v, {})
        text = self.task["pr"].pop("news")["text"]
        self.assertIn("merge queue dropped it at this commit", text)
        self.assertIn("merge main into your branch", text)
        ghnews.pr_news(self.store, self.task, v, {})
        self.assertNotIn("news", self.task["pr"])  # once per commit
        # The person's Accept (or merge after checks): refused, no gh merge.
        calls = []
        self.patch(self.commands, "pr_view", lambda t: v)
        self.patch(self.commands, "gh", lambda *a, **k: (calls.append(a), (True, "", ""))[1])
        self.patch(self.commands, "note_checks", lambda *a: None)
        self.patch(self.commands, "merge_method", lambda repo: "--squash")
        why = self.commands.merge_now(self.store, self.task)
        self.assertIn("dropped it at this same commit", why)
        self.assertEqual((calls, self.task["attention"]), ([], why))
        self.assertNotIn("merge_queued", self.task)
        # Main merged in: a new commit queues as before.
        v = {**v, "headRefOid": "def"}
        self.assertEqual(self.commands.merge_now(self.store, self.task), self.commands.IN_QUEUE)
        self.assertEqual(len(calls), 1)

    def outside(self, v, entry):
        """One tick over the task, its pull request v, its queue entry (put there from outside Herdr); what GitHub was asked."""
        asked = []
        self.patch(self.tick, "queue_entry", lambda t: dict(entry))
        self.patch(self.tick, "unqueue", lambda q: (asked.append(q["id"]), (True, None))[1])
        self.patch(self.tick, "pr_view", lambda t: v)
        self.patch(self.tick, "pr_news", lambda *a: None)
        self.task["pr"]["checked"] = 0
        report = {"attention": [], "done": []}
        self.tick.facts(self.store, self.task, report)
        return asked, report

    def test_queued_again_from_outside_after_its_group_failed_comes_out_once(self):
        """#1174: an agent (or the Assistant) puts it back in the queue by hand at the commit whose group just failed:
        taken out again, Needs you stays; a second time at that commit is the person's call (followed)."""
        self.groups = [("g1", [7], ["unit"])]
        self.drop(self.task)
        attention = self.task["attention"]
        v = {"state": "OPEN", "headRefOid": "abc", "mergeable": "MERGEABLE", "statusCheckRollup": []}
        entry = {"in": True, "auto": False, "state": "OPEN", "id": "PR_n7", "mergeable": "MERGEABLE"}
        asked, report = self.outside(v, entry)
        self.assertEqual((asked, report.get("unqueued"), self.task["attention"]), (["PR_n7"], ["SHEP-1"], attention))
        self.assertNotIn("merge_queued", self.task)
        asked, report = self.outside(v, entry)
        self.assertEqual(asked, [])
        self.assertNotIn("attention", self.task)  # back_in_queue followed it: Merging
        self.assertTrue(self.task.get("merge_queued"))

    def test_a_conflicting_pull_request_never_sits_in_the_queue(self):
        """#1174: a pull request that conflicts with main sitting in (or set to join) the queue, as UNMERGEABLE: taken out,
        each time; its agent hears of the conflict as before (pr_news)."""
        v = {"state": "OPEN", "headRefOid": "abc", "mergeable": "CONFLICTING", "statusCheckRollup": []}
        for entry in ({"in": True, "auto": False, "state": "OPEN", "id": "PR_n7"}, {"in": False, "auto": True, "state": "OPEN", "id": "PR_n7"}):
            asked, _ = self.outside(v, entry)
            self.assertEqual(asked, ["PR_n7"])
            self.assertEqual(self.task["attention"], "It conflicts with the base branch.")
        # Nothing wrong with it: a pull request queued by hand is left alone.
        self.task.pop("attention")
        asked, _ = self.outside({**v, "mergeable": "MERGEABLE"}, {"in": True, "auto": False, "state": "OPEN", "id": "PR_n7"})
        self.assertEqual(asked, [])

    def test_a_hold_ending_never_queues_a_conflicting_pull_request(self):
        """#1174: main green again, but the held pull request now conflicts with it: not queued again; Needs you."""
        self.base.update(red="m1", checks=["unit"])
        self.groups = [("g1", [7], ["unit"])]
        self.drop(self.task)
        self.assertIn("base_hold", self.task)
        self.patch(self.systemic, "queue_entry", lambda t: {"in": False, "auto": False, "state": "OPEN", "mergeable": "CONFLICTING"})
        self.base.update(red=None, checks=[], head="m2")
        self.clock[0] += 3 * 60000
        self.tick.systemic_pass(self.store, {})
        self.assertEqual(self.merges, [])
        self.assertTrue(self.task["attention"].startswith("GitHub's merge queue removed it"))


class AcceptCommand(unittest.TestCase):
    """#1102, SHEP-275: a space's "When a task is accepted" command (tasks.accept_command) runs once a
    task is done, in the background, in its repo, with the task named in env vars; a failure is kept on
    the task and told to its Assistant, and the task stays done. A throwaway repo and settings file;
    hc is never run."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.after_accept as aa
        import shepherdr_task.github as github
        import shepherdr_task.settings as settings
        self.aa, self.github, self.mock = aa, github, mock
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.main = os.path.join(self.tmp, "repo")
        os.makedirs(self.main)
        self.settings = os.path.join(self.tmp, "shepherdr.json")
        self.store = Store([{"id": 4, "title": "Test databases", "state": "ready", "mode": "worktree", "space": "sp1",
                             "worktree": os.path.join(self.tmp, "wt"), "branch": "task/4-test-databases", "base": "main"}])
        self.store.loc["folder"] = self.main
        self.task = self.store.data["tasks"][0]
        self.spawned = []
        for mod, name, value in ((settings, "SETTINGS", self.settings), (aa, "LOGS", os.path.join(self.tmp, "logs")),
                                 (aa, "spawn", lambda folder, i: self.spawned.append((folder, i))),
                                 (github, "mid_turn", lambda s, t: False), (github, "live_agents", lambda key: []),
                                 (github, "remove_worktree", lambda s, t: True)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def set_command(self, cmd, space=None, folder=None):
        layer = {"tasks": {"accept_command": cmd}, "folder": folder or self.main}
        with open(self.settings, "w") as f:
            json.dump({"spaces": {space: layer}} if space else {"everywhere": layer}, f)

    def run_it(self):
        """What `shepherdr-task _after-accept` does in the background, on this test's store."""
        import shepherdr_task.store as store
        with self.mock.patch.object(store, "Store", lambda loc: self.store), self.mock.patch.object(store, "locate", lambda f: self.store.loc):
            self.aa.cmd_after_accept(type("A", (), {"id": "4", "folder": self.main})())
        return self.task["after_accept"]

    def test_nothing_runs_without_a_command(self):
        self.github.finish(self.store, self.task)
        self.assertEqual(self.task["state"], "done")
        self.assertNotIn("after_accept", self.task)
        self.assertEqual(self.spawned, [])

    def test_a_spaces_command_starts_once_as_the_task_is_done(self):
        self.set_command("echo hi", space="sp1")
        self.github.finish(self.store, self.task)
        self.assertEqual(self.task["state"], "done")
        self.assertEqual(self.task["after_accept"]["state"], "running")
        self.assertEqual(self.spawned, [(self.main, 4)])
        self.github.finish(self.store, self.task)        # done again (a second merge pass): never twice
        self.assertEqual(len(self.spawned), 1)

    def test_another_spaces_command_isnt_this_ones(self):
        self.set_command("echo hi", space="sp2", folder=os.path.join(self.tmp, "other"))
        self.github.finish(self.store, self.task)
        self.assertEqual(self.spawned, [])

    def test_it_runs_in_the_repo_with_the_task_named(self):
        self.set_command('printf "%s|%s|%s|%s|%s" "$SHEPHERDR_TASK_ID" "$SHEPHERDR_TASK_NUMBER" "$SHEPHERDR_TASK_BRANCH" "$SHEPHERDR_TASK_WORKTREE" "$(pwd -P)" > out.txt')
        self.github.finish(self.store, self.task)
        r = self.run_it()
        self.assertEqual((r["state"], r["code"]), ("ok", 0))
        with open(os.path.join(self.main, "out.txt")) as f:
            self.assertEqual(f.read(), f"SHEP-4|4|task/4-test-databases|{self.task['worktree']}|{os.path.realpath(self.main)}")
        self.assertEqual(self.task["state"], "done")

    def test_a_failure_is_kept_and_the_task_stays_done(self):
        self.set_command("echo dropping test_SHEP_4; echo 'dropdb: database is in use' >&2; exit 3")
        self.github.finish(self.store, self.task)
        r = self.run_it()
        self.assertEqual((self.task["state"], r["state"], r["code"]), ("done", "failed", 3))
        self.assertEqual(r["tail"], "dropping test_SHEP_4\ndropdb: database is in use")
        with open(r["log"]) as f:
            self.assertIn("dropdb: database is in use", f.read())
        self.assertEqual(self.aa.failure_words(r), "it ended with exit code 3: dropdb: database is in use")
        self.assertTrue(self.aa.describe(r).startswith("failed, it ended with exit code 3: dropdb: database is in use (all its output: "))

    def test_one_still_running_after_its_time_is_stopped(self):
        self.set_command("echo started; sleep 30")
        self.github.finish(self.store, self.task)
        with self.mock.patch.object(self.aa, "TIMEOUT_S", 1):
            r = self.run_it()
        with open(r["log"]) as f:
            self.assertIn("Stopped: still running", f.read())
        self.assertEqual((r["state"], r["code"]), ("failed", None))
        self.assertEqual(self.aa.failure_words(r), "it was still running after 10 min: started")

    def test_the_done_row_says_it_failed(self):
        """core/tasks.js secondLine(): a Done row's line, in the window and on the web."""
        r = subprocess.run(["node", "--input-type=module", "-e",
                            "import { secondLine } from './core/tasks.js';"
                            "const t = (aa) => secondLine({ section: 'done', task: { state: 'done', after_accept: aa } }, null);"
                            "console.log(JSON.stringify([t(undefined), t({ state: 'ok', code: 0 }),"
                            " t({ state: 'failed', code: 3, tail: 'dropping\\ndropdb: in use' }), t({ state: 'failed', code: null })]));"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout), [None, None, "Cleanup failed (exit 3): dropdb: in use",
                                                "Cleanup failed: still running after 10 min"], r.stderr)


class UnpublishedBase(unittest.TestCase):
    """dmalis/shepherdr#260: ready never pushes commits of its base the remote doesn't have (the person's own, unpushed),
    against a real throwaway remote (a bare repo); gh never runs."""
    setUp, patch, git, commit = TaskFlow.setUp, TaskFlow.patch, TaskFlow.git, TaskFlow.commit

    def published(self):
        """The remote holds main as it is now; the task's branch is rebuilt from main's tip (its start)."""
        import shepherdr_task.github as github
        self.github = github
        self.remote = ReadyMergeGit.remote(self)
        self.git(self.main, "push", "-q", "origin", "main")
        return self.remote

    def restart(self):
        """The task's branch made again from local main's tip, as a start does."""
        wt = self.task["worktree"]
        self.git(wt, "reset", "-q", "--hard", "main")
        self.task["start"] = self.git(wt, "rev-parse", "HEAD")

    def held(self):
        return [subject for _, _, subject in self.github.unpublished(self.store, self.task)]

    def on_remote(self, ref="task/1"):
        return subprocess.run(["git", "--git-dir", self.remote, "rev-parse", "-q", "--verify", ref], capture_output=True, text=True).stdout.strip()

    def test_the_persons_unpushed_base_commit_is_refused_and_nothing_goes_out(self):
        self.published()
        self.commit(self.main, "owner's draft", "draft.txt")
        self.restart()
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.assertEqual(self.held(), ["owner's draft"])
        asked = []
        self.patch(self.github, "gh", lambda *a, **k: asked.append(a) or (True, "[]", ""))
        # its pull request in GitHub's merge queue: a refused push never takes it out (the check comes first)
        self.task["pr"] = {"number": 7, "url": "u7", "repo": "o/r"}
        with self.assertRaises(self.github.Unpublished) as e:
            self.github.pr_push(self.store, self.task, "o/r")
        self.assertIn("task/1 holds 1 commit of main that isn't on origin yet", str(e.exception))
        self.assertIn("owner's draft): its pull request would publish and merge it too. Nothing was pushed.", str(e.exception))
        self.assertIn(f"`git rebase --onto origin/main {self.task['start'][:12]}`", str(e.exception))
        self.assertEqual((self.on_remote(), asked), ("", []), "nothing pushed, GitHub never asked (no dequeue)")
        self.assertNotIn("pushed", self.task)

    def test_the_rebase_it_names_moves_only_the_tasks_own_commits(self):
        self.published()
        self.commit(self.main, "owner's draft", "draft.txt")
        self.restart()
        mine = self.commit(self.task["worktree"], "task work", "a.txt")
        with self.assertRaises(self.github.Unpublished) as e:
            self.github.pr_push(self.store, self.task, "o/r")
        cmd = re.search(r"`(git rebase --onto [^`]+)`", str(e.exception)).group(1).split()
        subprocess.run(cmd, cwd=self.task["worktree"], check=True, capture_output=True)
        self.assertEqual(self.held(), [])
        self.github.pr_push(self.store, self.task, "o/r")
        log = self.git(self.root, "--git-dir", self.remote, "log", "--format=%s", "task/1")
        self.assertEqual(log.splitlines(), ["task work", "base"])
        self.assertNotEqual(self.on_remote(), mine, "rebased")

    def test_a_base_the_person_pushed_since_passes(self):
        self.published()
        self.commit(self.main, "owner's draft", "draft.txt")
        self.restart()
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.git(self.main, "push", "-q", "origin", "main")
        self.assertEqual(self.held(), [])

    def test_one_pushed_rebased_under_another_id_passes(self):
        """The person rebased their commit onto GitHub's main before pushing it: the same change under another id."""
        self.published()
        self.commit(self.main, "owner's draft", "draft.txt")
        self.restart()
        self.commit(self.task["worktree"], "task work", "a.txt")
        other = os.path.join(self.root, "other")
        self.git(self.root, "clone", "-q", "-b", "main", self.remote, other)
        for k, v in (("user.name", "O"), ("user.email", "o@example.com"), ("commit.gpgsign", "false")):
            self.git(other, "config", k, v)
        self.commit(other, "someone else's", "other.txt")
        self.git(other, "push", "-q", "origin", "main")
        self.git(self.main, "pull", "-q", "--rebase", "origin", "main")
        self.git(self.main, "push", "-q", "origin", "main")
        self.assertEqual(self.held(), [], "its change is on the remote's main already")

    def test_a_catch_up_merge_of_an_unpushed_base_is_refused(self):
        self.published()
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.commit(self.main, "owner's draft", "draft.txt")
        self.git(self.task["worktree"], "merge", "-q", "--no-edit", "main")
        self.assertEqual(self.held(), ["owner's draft"])

    def test_a_branch_rebased_onto_the_persons_main_is_refused(self):
        """Its branch started from GitHub's main, then was rebased onto the person's unpushed one: their commit is on its
        own line now, and still refused."""
        self.published()
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.commit(self.main, "owner's draft", "draft.txt")
        self.git(self.task["worktree"], "rebase", "-q", "main")
        self.assertEqual(self.held(), ["owner's draft"])

    def test_a_main_moved_onto_its_work_is_refused(self):
        """The person fast-forwarded their main to part of the task's work, unpushed: refused (theirs to push, or not), and
        the rebase it names leaves that commit out too."""
        self.published()
        first = self.commit(self.task["worktree"], "task work 1", "a.txt")
        self.commit(self.task["worktree"], "task work 2", "b.txt")
        self.git(self.main, "merge", "-q", "--ff-only", first)
        self.assertEqual(self.held(), ["task work 1"])
        words = self.github.unpublished_words(self.store, self.task, self.github.unpublished(self.store, self.task))
        self.assertIn(f"`git rebase --onto origin/main {first[:12]}`", words)

    def follow(self, words):
        """Runs the rebase ready's words name, in the task's worktree."""
        cmd = re.search(r"`(git rebase --onto [^`]+)`", words).group(1).split()
        subprocess.run(cmd, cwd=self.task["worktree"], check=True, capture_output=True)

    def test_the_rebase_after_a_catch_up_merge_leaves_the_draft_out(self):
        """Review: its branch from GitHub's main, then the person's main (an unpushed draft) merged in. The rebase it names
        starts after the draft (never where the branch began, which would replay the draft as its own), and then the push
        has only the task's work."""
        self.published()
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.commit(self.main, "owner's draft", "draft.txt")
        self.git(self.task["worktree"], "merge", "-q", "--no-edit", "main")
        with self.assertRaises(self.github.Unpublished) as e:
            self.github.pr_push(self.store, self.task, "o/r")
        self.follow(str(e.exception))
        self.assertEqual(self.held(), [])
        self.github.pr_push(self.store, self.task, "o/r")
        log = self.git(self.root, "--git-dir", self.remote, "log", "--format=%s", "task/1")
        self.assertEqual(log.splitlines(), ["task work", "base"])

    def test_the_draft_replayed_under_a_new_id_is_refused(self):
        """Review: the draft rebased or cherry-picked onto the branch (a new id, the same change) is the draft still."""
        self.published()
        self.commit(self.task["worktree"], "task work", "a.txt")
        draft = self.commit(self.main, "owner's draft", "draft.txt")
        self.git(self.task["worktree"], "cherry-pick", draft)
        self.assertEqual(self.held(), ["owner's draft"])
        words = self.github.unpublished_words(self.store, self.task, self.github.unpublished(self.store, self.task))
        self.assertIn("rebuild your branch on origin/main with only your own commits", words)
        self.assertNotIn("git rebase --onto", words)

    def test_an_unpushed_merge_commit_of_published_parents_is_refused(self):
        """Review: a change made in a merge commit of the person's (both its parents on GitHub, the merge itself not)."""
        self.published()
        self.git(self.main, "checkout", "-q", "-b", "side")
        self.commit(self.main, "side work", "side.txt")
        self.git(self.main, "push", "-q", "origin", "side")
        self.git(self.main, "checkout", "-q", "main")
        self.git(self.main, "merge", "-q", "--no-ff", "--no-commit", "side")
        with open(os.path.join(self.main, "private.txt"), "w") as f:
            f.write("private\n")
        self.git(self.main, "add", "private.txt")
        self.git(self.main, "commit", "-q", "-m", "Merge side")
        self.restart()
        self.commit(self.task["worktree"], "task work", "a.txt")
        # side work is on GitHub, but only on its own branch: the pull request would merge it into main too
        self.assertEqual(self.held(), ["Merge side", "side work"])

    def test_the_push_url_is_where_the_base_is_read(self):
        """Review: a remote whose pushurl is another repo than its url: its base is read where the push goes."""
        self.published()
        fetched = os.path.join(self.root, "fetched.git")
        self.git(self.root, "clone", "-q", "--bare", self.remote, fetched)
        self.git(self.main, "remote", "set-url", "origin", fetched)
        self.git(self.main, "remote", "set-url", "--push", "origin", self.remote)
        self.commit(self.main, "owner's draft", "draft.txt")
        self.git(self.main, "push", "-q", fetched, "main")  # on the fetch repo only
        self.restart()
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.assertEqual(self.held(), ["owner's draft"])
        with self.assertRaises(self.github.Unpublished):
            self.github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.on_remote(), "")
        self.git(self.main, "push", "-q", "origin", "main")  # its push URL: the place the push goes has it now
        self.assertEqual(self.held(), [])

    def test_a_stacked_tasks_parent_not_pushed_yet_is_named(self):
        """Review: its base is a live task's branch GitHub doesn't have yet: pushing this one would publish it (and what it
        holds), so that task's ready goes first. One merged and gone from GitHub is the restack's."""
        self.published()
        self.git(self.main, "branch", "task/2", "main")
        parent = {"id": 2, "title": "Parent", "state": "running", "branch": "task/2", "base": "main"}
        self.store.data["tasks"].append(parent)
        self.task["base"] = "task/2"
        self.git(self.main, "checkout", "-q", "task/2")
        self.commit(self.main, "parent work", "p.txt")
        self.git(self.main, "checkout", "-q", "main")
        self.restart_on("task/2")
        self.commit(self.task["worktree"], "child work", "c.txt")
        held = self.github.unpublished(self.store, self.task)
        self.assertTrue(held)
        with self.assertRaises(self.github.Unpublished) as e:
            self.github.pr_push(self.store, self.task, "o/r")
        self.assertIn("task/2 isn't on origin: its pull request would have no base there", str(e.exception))
        self.assertIn('task/2 is the task "Parent"\'s branch: its own ready pushes it.', str(e.exception))
        self.assertEqual(self.on_remote(), "")
        parent["state"] = "done"
        self.assertFalse(self.github.unpublished(self.store, self.task))

    def test_a_published_base_and_no_base_on_the_remote_pass(self):
        import shepherdr_task.github as github
        self.github = github
        self.remote = ReadyMergeGit.remote(self)  # nothing pushed: the remote has no main (GitHub says so at the PR)
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.assertEqual(self.held(), [])
        self.git(self.main, "push", "-q", "origin", "main")
        self.assertEqual(self.held(), [])
        self.task["base"] = self.task["start"][:9]  # a commit for a base (#1533): pr_open says that itself
        self.assertEqual(self.held(), [])

    def test_a_stacked_tasks_parent_is_named(self):
        """Its base is another task's branch here: the commits on it that aren't pushed are that task's to push."""
        self.published()
        self.git(self.main, "branch", "task/2", "main")
        self.git(self.main, "push", "-q", "origin", "task/2")
        self.store.data["tasks"].append({"id": 2, "title": "Parent", "state": "running", "branch": "task/2", "base": "main"})
        self.task["base"] = "task/2"
        self.git(self.main, "checkout", "-q", "task/2")
        self.commit(self.main, "parent work", "p.txt")
        self.git(self.main, "checkout", "-q", "main")
        self.restart_on("task/2")
        self.commit(self.task["worktree"], "child work", "c.txt")
        held = self.github.unpublished(self.store, self.task)
        self.assertEqual([x[2] for x in held], ["parent work"])
        words = self.github.unpublished_words(self.store, self.task, held)
        self.assertIn('task/2 is the task "Parent"\'s branch: its own ready pushes them. Run ready again once it has.', words)

    def restart_on(self, ref):
        wt = self.task["worktree"]
        self.git(wt, "reset", "-q", "--hard", ref)
        self.task["start"] = self.git(wt, "rev-parse", "HEAD")

    def test_ready_refuses_it_before_anything_and_the_task_stays_working(self):
        """cmd_ready refuses it with the review and collision refusals: still Working, no summary taken, finalize never run."""
        self.published()
        self.commit(self.main, "owner's draft", "draft.txt")
        self.restart()
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.patch(self.commands, "github", lambda s: "o/r")
        self.patch(self.commands, "finalize", lambda s, t: self.fail("finalize ran"))
        self.patch(self.commands, "review_refusal", lambda s, t, wt: None)
        self.patch(self.commands, "own_core_check", lambda: None)
        self.patch(self.commands, "refresh_sessions", lambda *a, **k: None)
        import argparse
        args = argparse.Namespace(id="SHEP-1", json=True, folder=None, summary="Done", details=None, proof=None, pr=None,
                                  agents_md=None, nothing=False, told=None, pr_title=None, pr_body=None, draft=False)
        with self.assertRaises(self.github.Unpublished.__mro__[1]) as e:
            self.commands.cmd_ready(args)
        self.assertIn("isn't on origin yet", str(e.exception))
        self.assertEqual((self.task["state"], self.task.get("summary"), self.on_remote()), ("running", None, ""))


class PushedRepo(unittest.TestCase):
    """dmalis/shepherdr#352: the GitHub repo ready works with is the one its remote pushes to, never gh's own pick (the
    parent, in a fork's clone); #385: one GitHub says is archived merges here."""
    setUp, patch, git, commit = TaskFlow.setUp, TaskFlow.patch, TaskFlow.git, TaskFlow.commit

    def test_the_remote_url_forms(self):
        import shepherdr_task.github as github
        for url, want in (("https://github.com/me/shop.git", "me/shop"), ("https://github.com/me/shop", "me/shop"),
                          ("git@github.com:me/shop.git", "me/shop"), ("ssh://git@github.com/me/my.shop.git", "me/my.shop"),
                          ("https://github.com/me/shop/", "me/shop"), ("https://gitlab.com/me/shop.git", None)):
            self.git(self.main, "remote", "remove", "origin") if "origin" in self.git(self.main, "remote").split() else None
            self.git(self.main, "remote", "add", "origin", url)
            self.assertEqual(github.pushed_repo(self.main), want, url)
        self.git(self.main, "remote", "set-url", "--push", "origin", "git@github.com:me/fork.git")
        self.assertEqual(github.pushed_repo(self.main), "me/fork", "its push URL first")
        self.git(self.main, "remote", "remove", "origin")
        self.assertIsNone(github.pushed_repo(self.main))

    def asks(self, answers):
        import shepherdr_task.github as github
        asked = []
        self.patch(github.shutil, "which", lambda x: "/usr/bin/gh")
        self.patch(github, "gh", lambda *a, **k: asked.append(a) or answers.get(a[2] if len(a) > 2 and not a[2].startswith("-") else "", (False, "", "no")))
        return github, asked

    def test_a_forks_clone_asks_about_its_own_remote(self):
        self.git(self.main, "remote", "add", "origin", "https://github.com/me/shop.git")
        self.git(self.main, "remote", "add", "upstream", "https://github.com/them/shop.git")
        github, asked = self.asks({"me/shop": (True, json.dumps({"nameWithOwner": "me/shop", "isArchived": False}), "")})
        # an answer kept from before (gh's own pick: the parent) is asked again, never used for its hour
        self.store.data["github"] = {"repo": "them/shop", "at": github.now()}
        self.assertEqual(github.github(self.store), "me/shop")
        self.assertEqual(asked, [("repo", "view", "me/shop", "--json", "nameWithOwner,isArchived")])
        self.assertEqual(github.github(self.store), "me/shop")
        self.assertEqual(len(asked), 1, "kept for its hour once asked about this remote")

    def test_a_cache_from_before_naming_this_same_repo_stands(self):
        """Review: one kept from before #352 (no "from") that names the repo its remote pushes to is still good: for its
        hour, and as the answer when GitHub's request limit refuses the asking again."""
        self.git(self.main, "remote", "add", "origin", "https://github.com/me/shop.git")
        github, asked = self.asks({})
        self.store.data["github"] = {"repo": "Me/Shop", "at": github.now()}
        self.assertEqual((github.github(self.store), asked), ("Me/Shop", []))
        self.store.data["github"] = {"repo": "me/shop", "at": github.now() - 2 * 3600000}
        github, asked = self.asks({"me/shop": (False, "", "HTTP 403: API rate limit exceeded for user")})
        self.assertEqual(github.github(self.store), "me/shop")
        self.assertEqual(len(asked), 1)

    def test_a_pull_request_kept_from_before_is_worked_on_its_own_repo(self):
        """Review: a pull request recorded on another repo than the one asked now (gh's old pick): its view, description
        and ready's summary all go to its own."""
        github, asked = self.asks({"7": (True, "OPEN", "")})
        self.patch(github, "pr_push", lambda *a: None)
        self.task["pr"] = {"number": 7, "url": "u7", "repo": "old/shop"}
        self.assertEqual(github.pr_open(self.store, self.task, "new/shop", "Changed summary")["number"], 7)
        repos = {a[a.index("--repo") + 1] for a in asked if "--repo" in a}
        self.assertEqual(repos, {"old/shop"}, asked)
        self.assertTrue(any(a[:2] == ("pr", "comment") for a in asked), asked)

    def test_an_archived_repo_merges_here(self):
        self.git(self.main, "remote", "add", "origin", "https://github.com/me/shop.git")
        github, asked = self.asks({"me/shop": (True, json.dumps({"nameWithOwner": "me/shop", "isArchived": True}), "")})
        self.assertIsNone(github.github(self.store))
        self.assertIsNone(github.github_unreachable(self.store))
        self.assertEqual(github.archived(self.store), "me/shop")

    def test_an_archived_repo_with_a_pull_request_already_is_said(self):
        """One recorded, one its agent opened by hand (GitHub still lists them), or GitHub not answering: never merged here
        behind it (ready, and Accept's own_open_pr())."""
        self.git(self.main, "remote", "add", "origin", "https://github.com/me/shop.git")
        view = (True, json.dumps({"nameWithOwner": "me/shop", "isArchived": True}), "")
        self.asks({"me/shop": view, "": (True, "[]", "")})
        self.commit(self.task["worktree"], "task work", "a.txt")
        self.patch(self.commands, "merge_policy", lambda s, t: "ask")
        self.task["pr"] = {"number": 7, "url": "u7", "repo": "me/shop"}
        msg = self.commands.finalize(self.store, self.task)
        self.assertIn("is ready, but: \"Flow\" has pull request #7 on me/shop, which is archived (read-only): it can't take "
                      "a push or merge there, and merging here would leave it open.", msg)
        self.task.pop("pr")
        self.task.pop("attention")
        mine = json.dumps([{"number": 8, "url": "u8", "isCrossRepository": False, "baseRefName": "main", "headRefOid": "x"}])
        for answer, said in (((True, mine, ""), "has pull request #8 on me/shop"), ((False, "", "HTTP 502"), "Couldn't ask GitHub")):
            self.store.data.pop("github", None)
            self.asks({"me/shop": view, "": answer})
            self.assertIn(said, self.commands.finalize(self.store, self.task))
            self.task.pop("attention", None)
            with self.assertRaises(Exception) as e:
                self.commands.own_open_pr(self.store, self.task)
            self.assertIn(said, str(e.exception))
            self.assertIn("nothing merged", str(e.exception))
        self.store.data.pop("github", None)
        self.asks({"me/shop": view, "": (True, "[]", "")})
        self.assertIsNone(self.commands.own_open_pr(self.store, self.task))
        msg = self.commands.finalize(self.store, self.task)
        self.assertIn("Its GitHub repo me/shop is archived (read-only), so nothing was pushed and no pull request opened", msg)
        self.assertNotIn("attention", self.task)

    def test_another_host_asks_gh_as_before(self):
        self.git(self.main, "remote", "add", "origin", "https://ghe.example.com/me/shop.git")
        github, asked = self.asks({"": (True, "me/shop", "")})
        self.assertEqual(github.github(self.store), "me/shop")
        self.assertEqual(asked, [("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner")])


class PushedForItsMerge(unittest.TestCase):
    """dmalis/shepherdr#74: pr_push() keeps the commit it pushed (or found already there) for its merge to be pinned
    to, and when; the same commit again keeps its time."""
    setUp, patch, git, commit = TaskFlow.setUp, TaskFlow.patch, TaskFlow.git, TaskFlow.commit
    remote = ReadyMergeGit.remote

    def test_the_commit_pushed_is_kept_with_when(self):
        import shepherdr_task.github as github
        clock = [1000]
        self.patch(github, "now", lambda: clock[0])
        self.remote()
        wt = self.task["worktree"]
        first = self.commit(wt, "work", "a.txt")
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.task["pushed"], {"sha": first, "at": 1000})
        clock[0] = 2000
        github.pr_push(self.store, self.task, "o/r")  # already there: the same push
        self.assertEqual(self.task["pushed"], {"sha": first, "at": 1000})
        self.git(wt, "push", "-q", "origin", "task/1:task/1")
        second = self.commit(wt, "rebased", "b.txt")
        self.git(wt, "push", "-q", "origin", "task/1:task/1")  # its agent pushed it itself, then ready
        clock[0] = 3000
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.task["pushed"], {"sha": second, "at": 3000})


class RebasedPush(unittest.TestCase):
    """dmalis/shepherdr#97: ready's push of a rebased branch, against a real throwaway remote (a bare repo); gh never
    runs. Only GitHub's bare "(failed)" refusal is faked (refusing()): its words, then the real push."""
    setUp, patch, git, commit = TaskFlow.setUp, TaskFlow.patch, TaskFlow.git, TaskFlow.commit
    remote = ReadyMergeGit.remote
    GITHUB_FAILED = ("To https://github.com/o/r.git\n ! [remote rejected]   task/1 -> task/1 (failed)\n"
                     "error: failed to push some refs to 'https://github.com/o/r.git'")

    def rebased(self):
        """Its branch pushed by ready, main moved on, the branch rebased onto it: (the remote, the commit GitHub has, the
        rebased tip)."""
        import shepherdr_task.github as github
        remote = self.remote()
        self.git(self.main, "push", "-q", "origin", "main")
        wt = self.task["worktree"]
        self.commit(wt, "work", "a.txt")
        github.pr_push(self.store, self.task, "o/r")
        there = self.at(remote)
        self.commit(self.main, "main moved", "main.txt")
        self.git(self.main, "push", "-q", "origin", "main")  # on GitHub: a commit only here is refused (#260)
        self.git(wt, "rebase", "-q", "main")
        return remote, there, self.git(wt, "rev-parse", "HEAD")

    def at(self, remote):
        return self.git(self.root, "--git-dir", remote, "rev-parse", "task/1")

    def pushes(self, refused=0):
        """Every git push ready runs, its arguments; GitHub refuses the first `refused` with its bare "failed"."""
        import shepherdr_task.github as github
        try:
            import shepherdr_task.rebased_push as rebased_push
            self.patch(rebased_push, "RETRY_S", 0)
        except ImportError:  # main before the fix (the before-check runs these there)
            pass
        real, seen = github.git, []

        def git(cwd, *args):
            if args[:1] == ("push",) and "--delete" not in args:
                seen.append(args)
                if len(seen) <= refused:
                    return False, "", self.GITHUB_FAILED
            return real(cwd, *args)
        self.patch(github, "git", git)
        return seen

    def test_a_rebased_branch_pushes_with_a_lease_on_the_commit_github_has(self):
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        seen = self.pushes()
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.at(remote), tip)
        self.assertIn(f"--force-with-lease=refs/heads/task/1:{there}", seen[0])
        self.assertEqual(self.task["pushed"]["sha"], tip)

    def test_a_stale_tracking_ref_is_no_refusal(self):
        """Its tracking ref behind GitHub's branch (pushed there another way), the commit there one its branch was at
        before the rebase: leased on that commit, never refused as stale info."""
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        self.git(self.main, "update-ref", "refs/remotes/origin/task/1", self.task["start"])
        self.task.pop("pushed")  # nor kept by Herdr: only the branch's own history (its reflog) had it
        self.pushes()
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.at(remote), tip)

    def test_a_taken_branch_with_no_saved_tip_is_leased_on_the_commit_it_had(self):
        """eliasstravik/shepherdr 1600's case: a pull request the task took, no lease kept and no tracking ref, its branch
        rebased: pushed with a lease on the commit there (its branch had it before the rebase), not refused as
        non-fast-forward."""
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        self.git(self.main, "push", "-q", remote, f"{there}:refs/heads/taken")  # by path: no tracking ref for it
        self.task["pr"] = {"branch": "taken", "taken": True, "url": "u", "repo": "o/r"}
        seen = self.pushes()
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "taken"), tip)
        self.assertIn(f"--force-with-lease=refs/heads/taken:{there}", seen[0])

    def test_a_commit_someone_else_pushed_is_still_refused_and_said(self):
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        other = os.path.join(self.root, "other")
        self.git(self.root, "clone", "-q", "-b", "task/1", remote, other)
        for k, v in (("user.name", "O"), ("user.email", "o@example.com"), ("commit.gpgsign", "false")):
            self.git(other, "config", k, v)
        outsider = self.commit(other, "someone else's", "b.txt")
        self.git(other, "push", "-q", "origin", "task/1")
        self.pushes()
        with self.assertRaises(self.commands.Fail) as e:
            github.pr_push(self.store, self.task, "o/r")
        self.assertIn("someone else pushed", str(e.exception))
        self.assertIn("stale info", str(e.exception))
        self.assertEqual(self.at(remote), outsider)

    def outsider(self, remote):
        """Someone else pushes to GitHub's branch from their own clone: their commit."""
        other = os.path.join(self.root, "other")
        self.git(self.root, "clone", "-q", "-b", "task/1", remote, other)
        for k, v in (("user.name", "O"), ("user.email", "o@example.com"), ("commit.gpgsign", "false")):
            self.git(other, "config", k, v)
        sha = self.commit(other, "someone else's", "b.txt")
        self.git(other, "push", "-q", "origin", "task/1")
        return sha

    def test_someone_elses_push_already_fetched_is_still_refused(self):
        """A fetch moved the tracking ref to their commit: that is no lease on it (review round 1's blocker)."""
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        outsider = self.outsider(remote)
        self.git(self.main, "fetch", "-q", "origin")
        self.assertEqual(self.git(self.main, "rev-parse", "refs/remotes/origin/task/1"), outsider)
        self.pushes()
        with self.assertRaisesRegex(self.commands.Fail, "someone else pushed"):
            github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.at(remote), outsider)

    def test_a_commit_made_while_it_waits_to_push_again_is_never_pushed_in_its_place(self):
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        seen = self.pushes(refused=1)
        real_push = github.git

        def git(cwd, *args):
            got = real_push(cwd, *args)
            if args[:1] == ("push",) and len(seen) == 1 and not os.path.exists(os.path.join(self.task["worktree"], "later")):
                self.commit(self.task["worktree"], "later", "later")  # its agent commits during the pause
            return got
        self.patch(github, "git", git)
        with self.assertRaisesRegex(self.commands.Fail, "without giving a reason"):
            github.pr_push(self.store, self.task, "o/r")
        self.assertEqual((self.at(remote), len(seen)), (there, 1))

    def test_a_5xx_is_pushed_again_whatever_github_adds(self):
        import shepherdr_task.rebased_push as rebased_push
        self.assertTrue(rebased_push.passing("", "remote: Service Unavailable\nerror: RPC failed; HTTP 503 curl 22 "
                                             "The requested URL returned error: 503\nfatal: the remote end hung up unexpectedly"))
        self.assertFalse(rebased_push.passing("", "remote: error: GH013: Repository rule violations found\n"
                                              " ! [remote rejected] b -> b (push declined due to repository rule violations)"))

    def test_githubs_reason_leads_a_long_refusal(self):
        import shepherdr_task.github as github
        import shepherdr_task.rebased_push as rebased_push
        err = ("remote: error: GH013: Repository rule violations found for refs/heads/b.\n" +
               "".join(f"remote: - detail {i}\n" for i in range(25)) + "To https://github.com/o/r.git\n"
               " ! [remote rejected] b -> b (push declined due to repository rule violations)\n"
               "error: failed to push some refs to 'https://github.com/o/r.git'")
        said = rebased_push.said("", err, False, github.push_error)
        self.assertTrue(said.startswith("remote: error: GH013: Repository rule violations found"), said)
        self.assertIn("push declined due to repository rule violations", said)

    def lookups_fail(self, times):
        """GitHub's branch can't be read (a 503) the first times looks: the pushes made."""
        import shepherdr_task.github as github
        seen = self.pushes()
        real, looks = github.git, []

        def git(cwd, *args):
            if args[:1] == ("ls-remote",):
                looks.append(args)
                if len(looks) <= times:
                    return False, "", "remote: Service Unavailable\nfatal: unable to access: The requested URL returned error: 503"
            return real(cwd, *args)
        self.patch(github, "git", git)
        return seen

    def test_a_branch_github_cant_show_is_never_pushed_on_the_tracking_ref(self):
        """Its lookup fails after a fetch moved the tracking ref to someone else's push: nothing is pushed over it
        (review round 2's blocker)."""
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        outsider = self.outsider(remote)
        self.git(self.main, "fetch", "-q", "origin")
        seen = self.lookups_fail(2)
        with self.assertRaisesRegex(self.commands.Fail, "Couldn't read task/1 on GitHub"):
            github.pr_push(self.store, self.task, "o/r")
        self.assertEqual((self.at(remote), len(seen)), (outsider, 0))

    def test_a_lookup_that_fails_once_is_tried_again(self):
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        self.lookups_fail(1)
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual(self.at(remote), tip)

    def test_a_4xx_is_no_passing_refusal(self):
        import shepherdr_task.rebased_push as rebased_push
        self.assertFalse(rebased_push.passing("", "remote: Forbidden\nerror: RPC failed; HTTP 403 curl 22 The requested "
                                              "URL returned error: 403\nfatal: the remote end hung up unexpectedly"))

    def test_githubs_bare_failed_is_pushed_again_once(self):
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        seen = self.pushes(refused=1)
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual((self.at(remote), len(seen)), (tip, 2))
        self.assertEqual(seen[0], seen[1])  # the same lease
        self.assertEqual(self.task["pushed"]["sha"], tip)

    def test_githubs_bare_failed_twice_says_it_gave_no_reason(self):
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        seen = self.pushes(refused=5)
        with self.assertRaises(self.commands.Fail) as e:
            github.pr_push(self.store, self.task, "o/r")
        said = str(e.exception)
        self.assertIn("GitHub refused the push without giving a reason, 3 times, seconds apart", said)
        self.assertIn("(failed)", said)
        self.assertEqual((self.at(remote), len(seen)), (there, 3))

    def test_githubs_bare_failed_twice_then_the_third_push_goes_through(self):
        """Layer 8 (#832; Feedback 6b5ddcd986, d07ad2d82c): one retry wasn't always enough; a second, after a longer
        pause, pushes it without the agent running ready again"""
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        seen = self.pushes(refused=2)
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual((self.at(remote), len(seen)), (tip, 3))
        self.assertEqual(self.task["pushed"]["sha"], tip)

    def test_a_refusal_with_githubs_reason_says_it_and_is_not_tried_again(self):
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        hook = os.path.join(remote, "hooks", "pre-receive")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho 'GH013: Repository rule violations found for refs/heads/task/1.' >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        seen = self.pushes()
        with self.assertRaises(self.commands.Fail) as e:
            github.pr_push(self.store, self.task, "o/r")
        self.assertIn("GH013: Repository rule violations found", str(e.exception))
        self.assertNotIn("without giving a reason", str(e.exception))
        self.assertEqual((self.at(remote), len(seen)), (there, 1))

    def test_a_remote_that_drops_the_push_once_takes_it_the_second_time(self):
        """A real refusal for now, from the remote itself: its ref update aborted once (the link then drops)."""
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        hook = os.path.join(remote, "hooks", "reference-transaction")
        with open(hook, "w") as f:
            f.write(f'#!/bin/sh\nif [ "$1" = prepared ] && [ ! -f {self.root}/once ]; then touch {self.root}/once; exit 1; fi\n')
        os.chmod(hook, 0o755)
        seen = self.pushes()
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual((self.at(remote), len(seen)), (tip, 2))

    def test_a_push_github_took_after_all_is_done(self):
        """Refused in words, yet there when looked at again: pushed, no second try."""
        import shepherdr_task.github as github
        remote, there, tip = self.rebased()
        real = github.git
        seen = []

        def git(cwd, *args):
            if args[:1] == ("push",):
                seen.append(args)
                real(cwd, *args)
                return False, "", self.GITHUB_FAILED
            return real(cwd, *args)
        try:
            import shepherdr_task.rebased_push as rebased_push
            self.patch(rebased_push, "RETRY_S", 0)
        except ImportError:
            pass
        self.patch(github, "git", git)
        github.pr_push(self.store, self.task, "o/r")
        self.assertEqual((self.at(remote), len(seen), self.task["pushed"]["sha"]), (tip, 1, tip))


class ReadyAndPrFlow(unittest.TestCase):
    """SHEP-283: ready and pull request fixes (#1207, #1208, #1087, #1155, #1194, #1204, #1116), in TaskFlow's throwaway
    repo and store; hc and gh are never run."""
    setUp, patch, git, commit, args = TaskFlow.setUp, TaskFlow.patch, TaskFlow.git, TaskFlow.commit, TaskFlow.args
    patch_new, remote = ReadyMergeGit.patch_new, ReadyMergeGit.remote
    taking = TaskFlow.taking

    # ---- #1207: an agent's own suggested next message in its input is nobody typing ----------------------------
    def typing_with(self, screen, lines):
        import shepherdr_task.news as news
        log = os.path.join(self.root, "log.jsonl")
        with open(log, "w") as f:
            for d in lines:
                f.write(json.dumps(d) + "\n")
        self.patch(news, "screen_raw", lambda address, there=None: screen)
        k = {"state": "live", "labels": {"shepherdr.resume": json.dumps({"kind": "claude", "log": log})}}
        return news.typing("t9", k)

    REPLY = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Out of rounds, waiting.\n\n"
                                                           "<hc suggest=\"added a round, go ahead\"/>"}]}}

    def test_a_suggested_reply_in_the_input_is_not_typing(self):
        self.assertIsNone(self.typing_with("❯ added a round, go ahead\n", [self.REPLY]))

    def test_any_of_three_suggested_replies_in_the_input_is_not_typing(self):
        three = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Merge it?\n\n<hc suggest=\"Yes, merge it\"/>\n"
                                                           "<hc suggest=\"Show me the diff\"/>\n<hc suggest=\"status?\"/>"}]}}
        self.assertIsNone(self.typing_with("❯ Show me the diff\n", [three]))
        self.assertIsNone(self.typing_with("❯ status?\n", [three]))
        self.assertEqual(self.typing_with("❯ no\n", [three]), "input")

    def test_other_words_in_the_input_are_typing(self):
        self.assertEqual(self.typing_with("❯ wait, one more thing\n", [self.REPLY]), "input")

    def test_a_suggestion_older_than_the_persons_last_message_counts_for_nothing(self):
        person = {"type": "user", "message": {"role": "user", "content": "ok"}}
        self.assertEqual(self.typing_with("❯ added a round, go ahead\n", [self.REPLY, person]), "input")

    def test_review_more_says_held_never_told_when_its_message_waits(self):
        import shepherdr_task.news as news
        self.task["reviews"] = [{"round": 1, "result": "report", "at": 2, "head": "abc"}]
        self.patch(self.commands, "caller_labels", lambda: {})
        self.patch(self.commands, "review_limits", lambda s, t: (True, 1 + int(t.get("review_rounds_added") or 0)))
        self.patch(self.commands, "workers", lambda s, t: [{"address": "t9"}])
        for r, word in (("held", "held"), ("sent", "told t9"), (None, "couldn't send it")):
            self.task.pop("review_rounds_added", None)
            self.patch(news, "send_or_hold", lambda address, text, how="send", r=r: r)
            self.said.clear()
            self.commands.cmd_review_more(self.args())
            self.assertIn(word, self.said[-1])
            if r == "held":
                self.assertNotIn("told", self.said[-1])

    # ---- #1208, #1087, #1155: the pull request's title, description and draft ------------------------------------
    def gh_with(self, body):
        import shepherdr_task.github as github
        asked = []

        def gh(*a, **k):
            asked.append(a)
            if a[:2] == ("pr", "view") and "body" in a:
                return True, body[0], ""
            if a[:2] == ("pr", "create"):
                return True, "https://github.com/o/r/pull/9", ""
            return (True, "OPEN", "") if a[:2] == ("pr", "view") else (True, "[]", "")
        self.patch(github, "gh", gh)
        return github, asked

    def test_a_second_ready_keeps_what_was_added_around_its_own_part(self):
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        github, asked = self.gh_with([""])
        github.pr_open(self.store, self.task, "o/r", "First")
        create = next(a for a in asked if a[:2] == ("pr", "create"))
        first = create[create.index("--body") + 1]
        self.assertTrue(first.startswith(github.MARK_START) and first.endswith(github.MARK_END))
        handed = first + "\n\n## Hand-off\n\nDeploy after the migration."
        github, asked = self.gh_with([handed])
        self.task["details"] = "- The second round's fix"
        github.pr_open(self.store, self.task, "o/r", "Second")
        edit = [a for a in asked if a[:2] == ("pr", "edit")]
        self.assertEqual(len(edit), 1)
        new = edit[0][edit[0].index("--body") + 1]
        self.assertIn("Second", new)
        self.assertIn("- The second round's fix", new)
        self.assertIn("## Hand-off\n\nDeploy after the migration.", new)
        self.assertNotIn("First", new)

    def test_an_older_unmarked_description_with_a_hand_added_section_is_left_alone(self):
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        self.task.update(pr={"number": 7, "url": "u", "repo": "o/r"})
        github, asked = self.gh_with([f"Task: {self.store.ref(self.task)}\n\n## Summary\n\nOld\n\n## Hand-off\n\nMine"])
        github.pr_open(self.store, self.task, "o/r", "New")
        self.assertEqual([a for a in asked if a[:2] == ("pr", "edit")], [])

    # ---- dmalis/shepherdr#272, #422: a link in the ready summary doesn't count toward its 160 characters -----------
    LINK = "https://claude.ai/code/artifact/0f7c2a91-4b3e-4d8a-9c61-2e5b7d9a1f30?view=proof&from=task"

    def ready_args(self, **k):
        import argparse
        return argparse.Namespace(**{"summary": None, "details": None, "pr_title": None, **k})

    def test_a_summary_with_its_artifacts_link_is_taken_when_its_words_fit(self):
        words = "Compared the five note apps on price, sync and offline use: Obsidian fits best, and the page shows why. Read it:"
        said = f"{words} {self.LINK}"
        self.assertGreater(len(said), 160)  # the reported case: refused before, though its words fit
        self.assertLessEqual(len(words), 160)
        self.assertEqual(self.commands.ready_words(self.ready_args(summary=said)), (said, ""))

    def test_a_summary_whose_words_are_too_long_is_still_refused_with_or_without_a_link(self):
        long = "word " * 40
        for said in (long, f"{long} {self.LINK}"):
            with self.assertRaises(self.commands.Fail) as e:
                self.commands.ready_words(self.ready_args(summary=said))
            self.assertIn("199 characters", str(e.exception))
            self.assertIn("a link doesn't count", str(e.exception))

    # ---- dmalis/shepherdr#261, #443: the pull request's title fits GitHub's 256 characters -------------------------
    def test_a_long_task_title_opens_its_pull_request_with_its_first_sentence(self):
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        para = ("Make the ready summary take the artifact link. " + "The brief asks for it and the words then had to be cut " * 6)
        self.task["title"] = para
        self.assertGreater(len(para), 256)
        github, asked = self.gh_with([""])
        github.pr_open(self.store, self.task, "o/r", "Done")
        create = next(a for a in asked if a[:2] == ("pr", "create"))
        self.assertEqual(create[create.index("--title") + 1], "Make the ready summary take the artifact link")

    def test_a_long_title_without_a_short_first_sentence_is_cut_at_a_word(self):
        import shepherdr_task.github as github
        title = "Fix the ready flow so that " + "every long title still opens its pull request and " * 8
        got = github.pr_title(self.store, {**self.task, "title": title})
        self.assertLessEqual(len(got), 256)
        self.assertTrue(got.endswith("…"))
        self.assertTrue(title.startswith(got[:-1]))
        self.assertTrue(title[len(got) - 1] == " ")  # cut at a word
        short = "Fix the login"
        self.assertEqual(github.pr_title(self.store, {**self.task, "title": short}), short)
        exact = "x" * 256
        self.assertEqual(github.pr_title(self.store, {**self.task, "title": exact}), exact)

    def test_an_agents_own_pr_title_past_256_is_refused_before_anything_changes(self):
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.ready_words(self.ready_args(summary="Done", pr_title="Fix " * 70))
        self.assertIn("GitHub takes 256 at most", str(e.exception))
        self.assertEqual(self.commands.ready_words(self.ready_args(summary="Done", pr_title="Fix " * 60)), ("Done", ""))
        # one kept on the task from before (ready took any length then) is fitted, so a retry never meets GitHub's refusal
        import shepherdr_task.github as github
        kept = github.pr_title(self.store, {**self.task, "pr_title": " ".join(["Fix"] * 70)})
        self.assertLessEqual(len(kept), 256)
        self.assertTrue(kept.endswith("…"))

    def test_ready_counts_a_summary_as_the_card_does(self):
        """The emoji case core/accept.test.js checks too: 160 code points, taken by ready and kept whole on the card."""
        said = "x" * 158 + " 👇 https://example.org/?artifact=a1b2c3"
        self.assertEqual(self.commands.summary_length(said), 160)
        self.assertEqual(self.commands.ready_words(self.ready_args(summary=said)), (said, ""))

    def test_ready_opens_with_the_agents_own_title_body_and_as_a_draft(self):
        import argparse
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        self.commands.pr_words(self.task, argparse.Namespace(pr_title="fix(api): retry  timeouts", pr_body="Short body.",
                                                             draft=True))
        github, asked = self.gh_with([""])
        github.pr_open(self.store, self.task, "o/r", "Done")
        create = next(a for a in asked if a[:2] == ("pr", "create"))
        self.assertEqual(create[create.index("--title") + 1], "fix(api): retry timeouts")
        self.assertEqual(create[create.index("--body") + 1], "Short body.")
        self.assertIn("--draft", create)
        # a later ready that gives a new title and body changes the open pull request's, once
        self.commands.pr_words(self.task, argparse.Namespace(pr_title="fix(api): retry", pr_body="Shorter.", draft=False))
        github, asked = self.gh_with(["Short body."])
        github.pr_open(self.store, self.task, "o/r", "Done")
        edits = [a for a in asked if a[:2] == ("pr", "edit")]
        # dmalis/shepherdr#635: in one edit, never the title taken alone and the description refused
        self.assertEqual(edits, [("pr", "edit", "9", "--repo", "o/r", "--body", "Shorter.", "--title", "fix(api): retry")])
        github, asked = self.gh_with(["Shorter."])
        github.pr_open(self.store, self.task, "o/r", "Done again")
        self.assertEqual([a for a in asked if a[:2] == ("pr", "edit")], [])  # its own words stay

    # ---- dmalis/shepherdr#692: the description from a file, never a path posted as one -----------------------------
    def cli_run(self, *argv):
        """shepherdr-task <argv> through cli.main, as an agent runs it; ready stops at ready_words and reviewed at Herdr's
        reviewer step, each keeping the args they got. (exit code, what it said, those args or None)"""
        import contextlib
        import io
        import shepherdr_task.review_records as review_records
        from shepherdr_task import cli
        got = []

        def stop(args):
            got.append(args)
            raise self.commands.Fail("stopped here by the test")
        self.patch(self.commands, "own_core_check", lambda: None)
        self.patch(self.commands, "ready_words", stop)
        self.patch(review_records, "cmd_reviewed", lambda args: got.append(args) or True)
        out = io.StringIO()
        with self.mock.patch.object(sys, "argv", ["shepherdr-task", *argv]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = cli.main()
        return code, out.getvalue(), (got[0] if got else None)

    def body_file(self, text, name="pr.md", mode="w"):
        path = os.path.join(self.root, name)
        with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
            f.write(text)
        return path

    BODY = "## Summary\n\nReads the description from a file.\n\n<!-- shepherdr:vision -->\n1. ✓ fits\n<!-- /shepherdr:vision -->\n"

    def test_ready_and_reviewed_read_the_description_from_pr_body_file(self):
        path = self.body_file(self.BODY)
        for verb in ("ready", "reviewed"):
            with self.subTest(verb=verb):
                code, said, args = self.cli_run(verb, "SHEP-1", "--pr-body-file", path)
                self.assertIsNotNone(args, said)
                self.assertEqual(args.pr_body, self.BODY)   # the file's text, UTF-8, never its path
        # the same path into the description as --pr-body: the pull request opens with the file's words
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        self.commands.pr_words(self.task, args)
        github, asked = self.gh_with([""])
        github.pr_open(self.store, self.task, "o/r", "Done")
        create = next(a for a in asked if a[:2] == ("pr", "create"))
        self.assertIn("Reads the description from a file.", create[create.index("--body") + 1])
        self.assertNotIn(path, create[create.index("--body") + 1])

    def test_a_path_given_as_pr_body_is_refused_naming_pr_body_file(self):
        path = self.body_file(self.BODY)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        for verb in ("ready", "reviewed"):
            for given in (path, f"  {path}\n", "pr.md"):   # whole value, stripped; relative to where it runs
                with self.subTest(verb=verb, given=given):
                    code, said, args = self.cli_run(verb, "SHEP-1", "--pr-body", given)
                    self.assertEqual(code, 1)
                    self.assertIsNone(args)   # refused before anything else
                    self.assertIn("--pr-body-file", said)
                    self.assertIn("is the path of a file", said)
        # words that only mention a file, or a path that names no file, are a description as written
        for given in ("See pr.md for the rest.", "missing.md", "Part of #692\npr.md"):
            with self.subTest(given=given):
                code, said, args = self.cli_run("ready", "SHEP-1", "--pr-body", given)
                self.assertEqual(args.pr_body, given)

    def test_pr_body_file_refuses_a_missing_empty_or_unreadable_file_with_why(self):
        empty, folder = self.body_file("  \n\n"), os.path.join(self.root, "notes")
        os.mkdir(folder)
        latin = self.body_file(b"caf\xe9\n", name="latin.md", mode="wb")
        utf16 = self.body_file("Part of #692\n".encode("utf-16-le"), name="utf16.md", mode="wb")   # no mark: NULs
        for given, why in ((os.path.join(self.root, "gone.md"), "isn't a file here"), (folder, "it's a folder"),
                           (empty, "is empty"), (latin, "isn't UTF-8"), (utf16, "NUL characters"),
                           ("", "needs the path")):
            with self.subTest(given=given):
                code, said, args = self.cli_run("ready", "SHEP-1", "--pr-body-file", given)
                self.assertEqual(code, 1)
                self.assertIsNone(args)
                self.assertIn(why, said)
        code, said, args = self.cli_run("ready", "SHEP-1", "--pr-body", "Text.", "--pr-body-file", self.body_file("x", name="x.md"))
        self.assertEqual((code, args), (1, None))
        self.assertIn("not both", said)
        self.assertNotIn("Text.", self.task.get("pr_body") or "")
        # a quiet hand-in (--nothing, --told) opens no pull request: a description file is refused before it can
        # mark anything Done
        self.patch(self.commands, "quiet_ready", lambda args: self.fail("refused first"))
        good = self.body_file(self.BODY, name="good.md")
        for quiet in (["--nothing"], ["--told", "Nothing new."]):
            for given in (empty, good):
                with self.subTest(quiet=quiet, given=given):
                    code, said, args = self.cli_run("ready", "SHEP-1", *quiet, "--pr-body-file", given)
                    self.assertEqual(code, 1)
                    self.assertIn("opens none", said)

    def test_the_refusal_names_a_path_the_shell_and_parser_keep_whole(self):
        for name in ("pr notes.md", "-notes.md"):
            with self.subTest(name=name):
                path = self.body_file(self.BODY, name=name)
                here = os.getcwd()
                self.addCleanup(os.chdir, here)
                os.chdir(self.root)
                code, said, args = self.cli_run("ready", "SHEP-1", f"--pr-body={name}")
                self.assertIn(f"--pr-body-file={__import__('shlex').quote(name)} instead", said)
                # the suggestion, as typed, is taken
                code, said, args = self.cli_run("ready", "SHEP-1", f"--pr-body-file={name}")
                self.assertEqual(args.pr_body, self.BODY)

    def test_an_agents_go_ahead_never_goes_to_another_machine_or_a_job(self):
        """dmalis/shepherdr#750, review round 1: there no caller's terminal can be read, so an agent's go-ahead sent with
        --on would count as the person's. It is refused here, as with --detach; the person's own goes as typed (a
        detached reviewed runs here, in the caller's own terminal, where reviewed itself tells them apart)."""
        from shepherdr_task import cli, vision_hold
        sent = []
        self.patch(cli, "remote", lambda machine, argv: sent.append((machine, argv)) or 0)
        for lead in (["--on", "box"], ["--detach"]):
            for go in (["--go-ahead", "Try again."], ["--go-ahead=Try again."]):
                with self.subTest(lead=lead, go=go):
                    sent.clear()
                    self.patch(vision_hold, "by_person", lambda args=None: False)
                    code, said, args = self.cli_run(*lead, "reviewed", "SHEP-1", *go)
                    self.assertEqual((code, sent, args), (1, [], None), "an agent's go-ahead: nothing sent or run")
                    self.assertIn("the person's own command", said)
                    self.patch(vision_hold, "by_person", lambda args=None: True)
                    code, said, args = self.cli_run(*lead, "reviewed", "SHEP-1", *go)
                    if lead[0] == "--on":
                        self.assertEqual((code, len(sent)), (0, 1), "the person's own goes as typed")
                    else:
                        self.assertEqual(args.go_ahead, "Try again.", "the person's own runs here")
        sent.clear()
        self.patch(vision_hold, "by_person", lambda args=None: False)
        self.assertEqual(self.cli_run("--on", "box", "reviewed", "SHEP-1")[0], 0)
        self.assertEqual(len(sent), 1, "a plain reviewed from an agent still goes")

    def test_a_shortened_go_ahead_is_refused_too(self):
        """SD-576, the Assistant's targeted fix: argparse took "--go" or "--go-a" for --go-ahead, so an agent's
        shortened one went to another machine or a job unchecked. It is refused there too, and no command takes a
        shortened option any more."""
        from shepherdr_task import cli, vision_hold
        sent = []
        self.patch(cli, "remote", lambda machine, argv: sent.append((machine, argv)) or 0)
        self.patch(vision_hold, "by_person", lambda args=None: False)
        for go in (["--go", "Try again."], ["--go-a=Try again."], ["--go-ah", "Try again."]):
            for lead in (["--on", "box"], ["--detach"]):
                with self.subTest(lead=lead, go=go):
                    code, said, args = self.cli_run(*lead, "reviewed", "SHEP-1", *go)
                    self.assertEqual((code, sent, args), (1, [], None), "an agent's go-ahead: nothing sent or run")
                    self.assertIn("the person's own command", said)
            with self.subTest(go=go), self.assertRaises(SystemExit):
                self.cli_run("reviewed", "SHEP-1", *go)   # here too: never read as --go-ahead
        self.assertEqual(self.cli_run("--on", "box", "reviewed", "SHEP-1", "--report", "r")[0], 0)
        self.assertEqual(len(sent), 1, "a whole option still goes")

    def test_a_hand_in_on_another_machine_is_checked_here_and_sent_as_typed(self):
        """Review rounds 1, 2 and the final check: `--on <machine> ready` goes there as typed, where the caller's file
        isn't: its path was taken as the description. A --pr-body that is a file's path here is refused here; nothing
        is rewritten, so --pr-body-file is read there (as --context and --design are), and --draft, -- and the rest
        mean there what they mean here."""
        from shepherdr_task import cli
        sent = []
        self.patch(cli, "remote", lambda machine, argv: sent.append((machine, argv)) or 0)
        path = self.body_file(self.BODY)
        for name in ("-1", "-2026-11-30.md", "-"):
            self.body_file(self.BODY, name=name)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        for argv in (["ready", "SHEP-1", "--pr-body", path], ["reviewed", "SHEP-1", f"--pr-body={path}"],
                     ["--detach", "ready", "SHEP-1", "--pr-body", path],
                     # a value or not to argparse depending on its version: a file here either way
                     ["ready", "SHEP-1", "--pr-body", "-1"], ["ready", "SHEP-1", "--pr-body", "-2026-11-30.md"],
                     ["ready", "SHEP-1", "--pr-body", "-"],
                     ["ready", "SHEP-1", "--pr-body", "Words.", "--pr-body", path]):   # the last one counts
            with self.subTest(argv=argv):
                code, said, _ = self.cli_run("--on", "box", *argv)
                self.assertEqual((code, sent), (1, []))   # nothing sent
                self.assertIn("on this machine", said)
                self.assertIn("runs on box", said)
                self.assertNotIn("$(cat", said)
        for argv in (["ready", "SHEP-1", "--summary", "Done.", "--pr-body", "Words.", "--draft"],
                     ["ready", "SHEP-1", "--pr-body", path, "--pr-body", "Words."],   # the last one counts
                     ["ready", "SHEP-1", "--pr-body", "--draft"],          # a missing value there, as here
                     ["ready", "SHEP-1", "--pr-body", "- first\n- second"],
                     ["ready", "SHEP-1", "--pr-body-file", "notes/pr.md"],  # a file there, read there
                     ["reviewed", "SHEP-1", f"--pr-body-file={path}"],
                     ["ready", "SHEP-1", "--", "--pr-body", path],          # after --, not an option
                     ["show", "SHEP-1", "--pr-body", path]):
            with self.subTest(argv=argv):
                code, said, _ = self.cli_run("--on", "box", *argv)
                self.assertEqual((code, sent[-1]), (0, ("box", argv)))   # as typed

    def test_a_newer_ready_saved_during_the_push_keeps_its_merge_pin(self):
        """dmalis/shepherdr#635 (review round 2): another ready saved its own hand-in (its own ready_try, its commit
        pinned) while this one pushed with the list let go: this one stops there, never pinning its own commit over the
        newer one's nor touching its pull request."""
        import shepherdr_task.github as github
        from shepherdr_task import rebased_push
        self.remote()
        self.commit(self.task["worktree"], "work", "a.txt")
        github, asked = self.gh_with([""])
        github.pr_open(self.store, self.task, "o/r", "First")
        self.task["ready_try"] = "mine"
        self.commit(self.task["worktree"], "more", "b.txt")
        real = rebased_push.push

        def push(*a, **k):
            got = real(*a, **k)
            self.task.update(ready_try="newer", pushed={"sha": "c" * 40, "at": 9})   # saved meanwhile, read again
            return got
        self.patch(rebased_push, "push", push)
        github, asked = self.gh_with([""])
        with self.assertRaises(github.Superseded):
            github.pr_open(self.store, self.task, "o/r", "Second")
        self.assertEqual(self.task["pushed"]["sha"], "c" * 40)
        self.assertEqual([a for a in asked if a[:2] == ("pr", "edit")], [])

    def test_accept_takes_a_draft_out_of_draft_before_merging(self):
        self.task.update(state="ready", pr={"number": 9, "url": "u", "repo": "o/r"}, pr_draft=True)
        self.task.setdefault("set", {})["proof"] = "off"  # SD-576: not about Proof (on, none yet: it holds)
        views = [{"state": "OPEN", "mergeable": "MERGEABLE", "mergeStateStatus": "DRAFT", "statusCheckRollup": [],
                  "headRefOid": "abc"}, {"state": "MERGED", "mergeCommit": {"oid": "f00"}}]
        asked = []
        self.patch(self.commands, "merge_method", lambda repo: "--squash")
        for name, value in (("pr_view", lambda t: views.pop(0)), ("gh", lambda *a, **k: (asked.append(a[:2]), (True, "", ""))[1]),
                            ("watch_main", lambda *a: None), ("update_main", lambda *a: None),
                            ("drop_branch", lambda s, t: None), ("finish", lambda s, t, even_if_busy=False: t.update(state="done")),
                            ("checks_missing", lambda *a: None), ("expected_checks", lambda *a: None),
                            ("note_checks", lambda *a: None)):
            self.patch(self.commands, name, value)
        self.assertIsNone(self.commands.merge_now(self.store, self.task))
        self.assertEqual(asked, [("pr", "ready"), ("pr", "merge")])

    # ---- #1194: ready works on the task's branch ---------------------------------------------------------------
    def test_ready_refuses_another_branch_checked_out(self):
        from shepherdr_task.base import Fail
        wt = self.task["worktree"]
        self.commit(wt, "part 1", "a.txt")
        self.commands.on_branch(self.task, wt)  # on its own branch: fine
        self.git(wt, "switch", "-q", "-c", "part-2")
        self.commit(wt, "part 2", "b.txt")
        with self.assertRaises(Fail) as e:
            self.commands.on_branch(self.task, wt)
        self.assertIn("part-2", str(e.exception))
        self.assertIn("task/1", str(e.exception))
        self.git(wt, "switch", "-q", "--detach", "task/1")
        self.commands.on_branch(self.task, wt)  # detached at its own tip: fine
        self.git(wt, "switch", "-q", "--detach", "part-2")
        with self.assertRaises(Fail):
            self.commands.on_branch(self.task, wt)

    def test_ready_keeps_a_stacked_task_off_its_base_pull_request(self):
        wt = self.task["worktree"]
        self.git(self.main, "branch", "feature", "main")
        base = self.git(self.main, "rev-parse", "feature")
        tip = self.commit(wt, "stacked change", "stack.txt")
        pr = {"number": 41, "state": "OPEN", "headRefName": "feature", "baseRefName": "main", "headRefOid": base}
        remote, asked = self.taking({41: pr})
        self.git(self.main, "push", "-q", "origin", "feature")
        self.task.update(base="feature", base_set=True)
        self.patch(self.commands, "gh", lambda *a, **k: (True, json.dumps([pr]), ""))
        for name in ("review_refusal", "find_proof", "already_merged"):
            self.patch(self.commands, name, lambda *a, **k: None)
        self.patch(self.commands, "task_settings", lambda *a: [])
        self.patch(self.commands, "merge_policy", lambda *a: "ask")
        self.commands.cmd_ready(self.args(summary="Done.", details=None, agents_md=None))
        self.assertEqual(self.task["pr"]["number"], 99)
        create = next(a for a in asked if a[:2] == ("pr", "create"))
        self.assertEqual(create[create.index("--base") + 1], "feature")
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "feature"), base)
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "task/1"), tip)

    def test_ready_links_a_merged_pr_for_its_branch(self):
        from shepherdr_task import github
        wt = self.task["worktree"]
        tip = self.commit(wt, "already landed", "landed.txt")
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.taking({12: {"state": "MERGED", "headRefName": "task/1", "headRefOid": tip, "mergeCommit": {"oid": tip}},
                     13: {"state": "MERGED", "headRefName": "another", "headRefOid": tip}})
        for name in ("review_refusal", "find_proof", "watch_main", "update_main"):
            self.patch(self.commands, name, lambda *a, **k: None)
        self.patch(self.commands, "task_settings", lambda *a: [])
        self.patch(self.commands, "finish", lambda s, t, **k: t.update(state="done"))
        self.patch(github, "pr_push", lambda *a: self.fail("a merged PR must not be pushed to"))
        args = self.args(pr="13", summary="Done.", details=None, agents_md=None)
        with self.assertRaisesRegex(self.commands.Fail, "is merged"):
            self.commands.cmd_ready(args)
        args.pr = "12"
        self.commands.cmd_ready(args)
        self.assertEqual((self.task["state"], self.task["merged"], self.task["pr"]["number"]), ("done", True, 12))
        self.assertIn("pull request #12 is merged", self.said[-1])

    def test_ready_ties_its_feedback_rows_when_its_pr_is_already_merged(self):
        # dmalis/shepherdr#370, review round 2: the merged-PR hand-in ties the brief's Feedback rows too; its refusal
        # (a merged pull request of another branch) ties none
        from shepherdr_task import github
        wt = self.task["worktree"]
        tip = self.commit(wt, "already landed", "landed.txt")
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.taking({12: {"state": "MERGED", "headRefName": "task/1", "headRefOid": tip, "mergeCommit": {"oid": tip}},
                     13: {"state": "MERGED", "headRefName": "another", "headRefOid": tip}})
        for name in ("review_refusal", "find_proof", "watch_main", "update_main"):
            self.patch(self.commands, name, lambda *a, **k: None)
        self.patch(self.commands, "task_settings", lambda *a: [])
        self.patch(self.commands, "finish", lambda s, t, **k: t.update(state="done"))
        self.patch(github, "pr_push", lambda *a: self.fail("a merged PR must not be pushed to"))
        tied = []
        self.patch(self.commands, "feedback_tie_at_ready", lambda s, t, merged=False: tied.append((t["state"], t.get("merged"), merged)))
        args = self.args(pr="13", summary="Done.", details=None, agents_md=None)
        with self.assertRaisesRegex(self.commands.Fail, "is merged"):
            self.commands.cmd_ready(args)
        self.assertEqual(tied, [])
        # review round 3: the task list's save fails (a full disk): nothing is tied, as nothing of the hand-in was kept
        # (this flow's list is in memory: its way out fails as a real list's save does; FeedbackTie's test runs a real one)
        from unittest import mock as umock
        from shepherdr_task import durable

        def full(st, kind, *rest):
            if kind is None:
                raise durable.NotSaved("Not saved: no space left on the device")
            return False
        args.pr = "12"
        with umock.patch.object(type(self.store), "__exit__", full):
            with self.assertRaises(durable.SaveError):
                self.commands.cmd_ready(args)
        self.assertEqual(tied, [])
        self.commands.cmd_ready(args)
        self.assertEqual(tied, [("done", True, True)])  # merged: its pull request's own description names its issue

    def test_ready_keeps_the_tasks_issue_when_its_work_is_only_in_its_base(self):
        # the final check: its work in main here, no pull request confirmed merged: the tie keeps the task's own issues,
        # never an open pull request's description (merged=False)
        for name in ("review_refusal", "find_proof", "watch_main", "update_main"):
            self.patch(self.commands, name, lambda *a, **k: None)
        self.patch(self.commands, "task_settings", lambda *a: [])
        self.patch(self.commands, "finish", lambda s, t, **k: t.update(state="done"))
        self.patch(self.commands, "in_base", lambda s, t: False)
        self.patch(self.commands, "already_merged", lambda s, t: {})
        self.task["pr"] = {"number": 12, "repo": "acme/shep"}
        tied = []
        self.patch(self.commands, "feedback_tie_at_ready", lambda s, t, merged=False: tied.append(merged))
        self.commands.cmd_ready(self.args(summary="Done.", details=None, agents_md=None))
        self.assertIn("already in", self.said[-1])
        self.assertEqual(tied, [False])

    def test_ready_pushes_a_rebased_taken_branch(self):
        from shepherdr_task import github, launch
        wt = self.task["worktree"]
        original = self.commit(wt, "original change", "taken.txt")
        remote, _ = self.taking({12: {"state": "OPEN", "headRefName": "taken", "headRefOid": original}})
        self.git(wt, "push", "-q", "origin", "task/1:refs/heads/taken")
        t = {"id": 2, "title": "Continue the branch", "mode": "worktree", "agents": []}
        self.store.data["tasks"].append(t)
        self.patch(launch, "WORKTREES", os.path.join(self.root, "trees"))
        self.patch(launch, "settings_for", lambda *a: {"tasks": {}})
        self.commands.take_pr(self.store, t, "12")
        taken = launch.folder_for(self.store, t)
        self.commit(self.main, "main moved", "main.txt")
        self.git(self.main, "push", "-q", "origin", "main")  # on GitHub: a commit only here is refused (#260)
        self.git(taken, "rebase", "main")
        rebased = self.git(taken, "rev-parse", "HEAD")
        self.assertNotEqual(original, rebased)
        self.assertEqual(github.pr_open(self.store, t, "o/r")["number"], 12)
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "taken"), rebased)
        outsider = self.commit(wt, "someone else pushed", "other.txt")
        self.git(wt, "push", "-q", "--force", "origin", "task/1:refs/heads/taken")
        self.commit(taken, "one more task change", "taken.txt")
        with self.assertRaisesRegex(self.commands.Fail, "stale info"):
            github.pr_open(self.store, t, "o/r")
        self.assertEqual(self.git(self.root, "--git-dir", remote, "rev-parse", "taken"), outsider)

    # ---- #1116: a later round reviews what changed since the last one -------------------------------------------
    def test_the_refusal_names_what_changed_since_the_last_reviewed_commit(self):
        wt = self.task["worktree"]
        first = self.commit(wt, "work", "a.txt")
        self.task.update(review_gate=True, reviews=[{"round": 1, "result": "report", "at": 2, "head": first, "text": "1 major"}])
        self.task["head"] = self.commit(wt, "fix", "a.txt")
        self.patch(self.commands, "review_limits", lambda s, t: (True, 3))
        said = self.commands.review_refusal(self.store, self.task, wt)
        self.assertIn(f"git diff {first[:7]}..HEAD", said)


class ParallelCollisions(unittest.TestCase):
    """SHEP-320: tasks run in parallel, also on the same lines; a merge collision goes back to the later task's agent
    fast, naming the files and the task that merged first, the card says why in one line, and once fixed it is Ready
    again in its place, its new commit the person's to accept (#882: an Accept covers only the commit it was given on).
    A real throwaway origin, clone and worktrees; gh and hc are faked."""

    def setUp(self):
        from unittest import mock
        import shutil
        sys.path.insert(0, BIN)
        from cmdspace import commands
        import shepherdr_task.github as github
        import shepherdr_task.ghnews as ghnews
        import shepherdr_task.launch as launch
        import shepherdr_task.tick as tick
        self.commands, self.github, self.ghnews, self.launch, self.tick, self.mock = commands, github, ghnews, launch, tick, mock
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.origin, self.main, self.other = (os.path.join(self.root, x) for x in ("origin.git", "repo", "other"))
        self.git(self.root, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(self.root, "clone", "-q", self.origin, self.main)
        self.write(self.main, "app.txt", "title\nhello\nend\n")
        self.write(self.main, "other.txt", "x\n")
        self.commit(self.main, "first")
        self.git(self.main, "push", "-q", "origin", "main")
        self.start = self.git(self.main, "rev-parse", "HEAD")
        self.store = Store([])
        self.store.loc["folder"] = self.main
        self.patch(commands, "open_store", lambda args, write=True, wait=None: self.store)
        self.patch(commands, "view", lambda s, t, live=None, helpers=(): dict(t))
        self.patch(commands, "say", lambda *a: self.said.append(a))
        self.patch(commands, "live_agents", lambda key: [])
        self.patch(commands, "refresh_sessions", lambda *a: None)
        self.said, self.told = [], []
        self.patch(commands, "tell", lambda s, t, msg, args: (self.told.append(msg), ("t9", False))[1])

    def patch(self, mod, name, value):
        p = self.mock.patch.object(mod, name, value)
        p.start()
        self.addCleanup(p.stop)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                               *args], capture_output=True, text=True, check=True).stdout.strip()

    def write(self, cwd, name, text):
        with open(os.path.join(cwd, name), "w") as f:
            f.write(text)

    def commit(self, cwd, words):
        self.git(cwd, "add", "-A")
        self.git(cwd, "commit", "-q", "-m", words)
        return self.git(cwd, "rev-parse", "HEAD")

    def task(self, n, line, name="app.txt", state="running"):
        """Task n in its own worktree from the start, changing name's middle line to line, committed."""
        wt, br = os.path.join(self.root, f"wt{n}"), f"task/{n}"
        self.git(self.main, "worktree", "add", "-q", "-b", br, wt, self.start)
        self.write(wt, name, "title\n" + line + "\nend\n" if name == "app.txt" else line + "\n")
        self.commit(wt, f"task {n}")
        t = {"id": n, "title": f"Task {n}", "state": state, "mode": "worktree", "worktree": wt, "branch": br, "base": "main",
             "start": self.start, "agents": []}
        self.store.data["tasks"].append(t)
        return t

    def merge_first(self, t, words="SHEP-1: Task 1 (#11)"):
        """t's work lands on GitHub's main as a squash commit (as GitHub would), from another clone."""
        self.git(self.root, "clone", "-q", self.origin, self.other)
        self.git(self.other, "fetch", "-q", t["worktree"], t["branch"])
        self.git(self.other, "merge", "-q", "--squash", "FETCH_HEAD")
        self.commit(self.other, words)
        self.git(self.other, "push", "-q", "origin", "main")

    def test_two_tasks_on_the_same_line_collide_and_its_agent_hears_what(self):
        a, b, c = self.task(1, "A"), self.task(2, "B"), self.task(3, "C", name="other.txt")
        self.assertIsNone(self.github.collision(self.store, b, fetch=True))  # nothing merged yet
        self.merge_first(a)
        hit = self.github.collision(self.store, b, fetch=True)
        self.assertEqual((hit["files"], hit["by"], hit["ref"]), (["app.txt"], ['"Task 1"'], "origin/main"))
        self.assertEqual(self.github.collision_reason(hit), "Conflicts with main after \"Task 1\" merged: its agent is rebasing")
        # SHEP-322: a merge titled the new way ("Task 1 (#11)", no key) is found by its pull request's number
        self.assertEqual(self.github.merged_by(self.store, "Task 1 (#11)"), None)
        a["pr"] = {"number": 11}
        self.assertEqual(self.github.merged_by(self.store, "Task 1 (#11)"), '"Task 1"')
        self.assertEqual(self.github.merged_by(self.store, "Someone else's (#12)"), None)
        words = self.github.collision_words(hit)
        self.assertIn("Files that collide with origin/main: app.txt.", words)
        self.assertIn("SHEP-1: Task 1 (#11)", words)
        self.assertIn("git rebase origin/main", words)
        self.assertIsNone(self.github.collision(self.store, c))  # behind, but clean: no collision
        # without a task's name in the base's commit: the card names the file
        self.assertEqual(self.github.collision_reason({**hit, "by": []}), "Conflicts with main in app.txt: its agent is rebasing")
        # its agent rebases and resolves: no collision any more
        self.git(b["worktree"], "fetch", "-q", "origin")
        r = subprocess.run(["git", "-C", b["worktree"], "rebase", "origin/main"], capture_output=True)
        self.assertNotEqual(r.returncode, 0)
        self.write(b["worktree"], "app.txt", "title\nA and B\nend\n")
        self.git(b["worktree"], "add", "app.txt")
        self.git(b["worktree"], "-c", "core.editor=true", "rebase", "--continue")
        self.assertIsNone(self.github.collision(self.store, b, fetch=True))

    def ready_args(self, **kw):
        import argparse
        return argparse.Namespace(id=f"SHEP-{kw.pop('n', 2)}", json=False, folder=None, summary="Fixed it", details=None, pr=None,
                                  agents_md=None, proof=None, nothing=False, told=None, **kw)

    def test_ready_refuses_a_branch_that_conflicts_with_its_base(self):
        a, b, c = self.task(1, "A"), self.task(2, "B"), self.task(3, "C", name="other.txt")
        self.merge_first(a)
        for name in ("take_pr", "pr_words"):
            self.patch(self.commands, name, lambda *x, **k: None)
        self.patch(self.commands, "review_refusal", lambda s, t, wt: None)
        self.patch(self.commands, "finalize", lambda s, t: f"{s.ref(t)} is ready.")
        self.patch(self.commands, "find_proof", lambda *x: None)
        self.patch(self.commands, "task_settings", lambda s, t: [])
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.cmd_ready(self.ready_args())
        self.assertIn("\"Task 2\"'s branch conflicts with origin/main, which moved on since it started (\"Task 1\" merged)", str(e.exception))
        self.assertIn("app.txt", str(e.exception))
        self.assertEqual(b["state"], "running")
        # behind but clean: ready
        self.commands.cmd_ready(self.ready_args(n=3))
        self.assertEqual(self.said[-1][2], "SHEP-3 is ready.")

    def test_a_merge_that_collides_goes_back_named_and_its_fix_asks_for_its_own_accept(self):
        """Changed on purpose by #882 (was: ..._merges_without_a_second_ask): the person's Accept was for the commit
        that collided; the fix is a new commit, which their Accept never covered, so its card asks again and says so."""
        a, b = self.task(1, "A"), self.task(2, "B", state="ready")
        b["pr"] = {"number": 12, "repo": "o/r", "checked": 5, "url": "https://github.example/o/r/pull/12"}
        b["head"] = collided = self.git(b["worktree"], "rev-parse", "HEAD").strip()
        self.merge_first(a)
        # GitHub at the commit the person accepts (#923: at another, their Accept holds and asks again)
        conflict = {"state": "OPEN", "mergeable": "CONFLICTING", "statusCheckRollup": [], "headRefOid": collided}
        self.patch(self.commands, "pr_view", lambda t: conflict)
        self.patch(self.commands, "merge_checks", lambda t, v, **k: v)
        self.patch(self.commands, "note_checks", lambda *x: None)
        import argparse
        with self.assertRaises(SystemExit):
            self.commands.cmd_accept(argparse.Namespace(id="SHEP-2", json=False, folder=None))  # the person's Mark as done
        self.assertEqual(b["state"], "running")
        self.assertEqual(b["merge_failed"], "Conflicts with main after \"Task 1\" merged: its agent is rebasing")
        self.assertIn("Files that collide with origin/main: app.txt.", self.told[-1])
        self.assertIn("rebase task/2 onto origin/main", self.told[-1])
        self.assertIn("hand it in again: the person's Accept was for this commit, and the new one lands as its Merge setting says.", self.told[-1])
        self.assertEqual(b["landing_accepted"]["head"], collided)
        # fixed (a new commit) and handed in again: Settings say ask first, so it waits for the person's Accept of the
        # fix, its card saying their Accept was for the commit that collided
        self.patch(self.commands, "github", lambda s: "o/r")
        self.patch(self.commands, "pr_open", lambda s, t, repo, summary: t["pr"])
        self.patch(self.commands, "merge_policy", lambda s, t: "ask")
        self.write(b["worktree"], "app.txt", "title\nA and B\nend\n")
        self.commit(b["worktree"], "the conflict resolved")
        b["head"] = fix = self.git(b["worktree"], "rev-parse", "HEAD").strip()
        msg = self.commands.finalize(self.store, b)
        self.assertEqual(b["state"], "ready")
        self.assertNotIn("auto_merge", b)
        self.assertNotIn("already asked to merge it", msg)
        self.assertNotIn("merge_asked", b)
        self.assertEqual(b["waits_why"], f"Waits for you to merge it: your Accept was for commit {collided[:7]} into main, "
                                         f"and it is commit {fix[:7]} into main now.")
        # a task never asked to merge still waits for the person
        msg = self.commands.finalize(self.store, b)
        self.assertNotIn("auto_merge", b)
        self.assertIn("The person marks it as done on its card", msg)

    def test_a_ready_tasks_conflict_shows_on_its_card_and_reaches_its_agent_with_the_files(self):
        a, b = self.task(1, "A"), self.task(2, "B", state="ready")
        b.update(pr={"number": 12, "repo": "o/r", "checked": 0, "url": "https://github.example/o/r/pull/12"}, ready_at=1)
        self.merge_first(a)
        conflict = {"state": "OPEN", "mergeable": "CONFLICTING", "statusCheckRollup": [], "headRefOid": "abc"}
        for name, value in (("pr_view", lambda t: conflict), ("note_checks", lambda *x: None), ("seen_pr", lambda s, t: None),
                            ("queue_entry", lambda t: None), ("needs_approval", lambda v: False),
                            ("checks_since", lambda s, t, v: 0), ("expected_checks", lambda s, t, h: []),
                            ("held_by_base", lambda s, t, v: False)):
            self.patch(self.tick, name, value)
        rests = []
        self.patch(self.ghnews, "resting", lambda s, t: rests[-1] if rests else None)
        self.patch(self.tick, "resting", lambda s, t: rests[-1] if rests else None)
        self.patch(self.ghnews, "pr_comments", lambda repo, n: [])
        report = {"attention": [], "done": []}
        # #1357: its agent mid-turn (just said ready): Needs you, the card naming what collided but never claiming
        # its agent rebases, and looked at again soon
        self.tick.facts(self.store, b, report)  # no auto_merge: the person hasn't asked to merge it
        self.assertEqual((b["state"], b["attention"]), ("ready", "It conflicts with the base branch."))
        self.assertEqual(b["merge_failed"], "Conflicts with main after \"Task 1\" merged")
        self.assertEqual(self.told, [])
        # dmalis/shepherdr#201: soon, though no sooner than a minute and slower the longer it waits
        self.assertLess(b["pr"]["checked"], self.tick.now() - self.tick.PR_EVERY + self.tick.PR_WAIT_MAX + 1000)
        # once it rests: handed back at once, Working, and only now "its agent is rebasing"
        rests.append({"address": "t9"})
        b["pr"]["checked"] = 0
        self.tick.facts(self.store, b, report)
        self.assertEqual(b["state"], "running")
        self.assertNotIn("attention", b)
        self.assertEqual(b["merge_failed"], "Conflicts with main after \"Task 1\" merged: its agent is rebasing")
        self.assertIn("Files that collide with origin/main: app.txt.", self.told[-1])
        self.assertIn("rebase task/2 onto origin/main", self.told[-1])
        self.assertEqual(report["merge_failed"][-1]["task"], "SHEP-2")

    def test_a_merge_tells_working_tasks_that_now_collide_at_once(self):
        a, b, c = self.task(1, "A"), self.task(2, "B"), self.task(3, "C", name="other.txt")
        d = self.task(4, "D", state="ready")
        d["pr"] = {"number": 14, "repo": "o/r", "checked": 99}
        self.merge_first(a)
        self.patch(self.github, "after_accept", lambda s, t: None)
        self.patch(self.github, "remove_worktree", lambda s, t: None)
        self.patch(self.github, "mid_turn", lambda s, t: True)
        a["merged"] = True
        self.github.finish(self.store, a)
        self.assertTrue(b.get("base_moved") and c.get("base_moved"))
        self.assertEqual(d["pr"]["checked"], 0)  # a Ready one's pull request is read at the next tick
        sent = []
        import shepherdr_task.news as news
        import shepherdr_task.heads_up as hu
        self.patch(news, "news_send", lambda address, text, check=True: (sent.append((address, text)), True)[1])
        self.patch(hu, "resting", lambda s, t: {"address": f"t{t['id']}"})  # its turn over: told now (#533)
        report = {}
        for t in (b, c):
            self.tick.heads_up(self.store, t, report)
        self.assertEqual(report["collides"], ["SHEP-2"])  # the clean one hears nothing
        self.assertEqual(sent[0][0], "t2")
        self.assertIn("main moved on to ", sent[0][1])
        self.assertIn("SHEP-1: Task 1 (#11), and now conflicts with your branch task/2 (\"Task 1\" merged)", sent[0][1])
        self.assertIn("app.txt", sent[0][1])
        self.assertNotIn("base_moved", b)
        b["base_moved"] = 1  # another merge elsewhere, the same collision: not told twice
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)

    def move_main(self, words, name="other.txt"):
        """Another merge lands on GitHub's main (after merge_first), changing only `name`: returns its short sha."""
        self.write(self.other, name, words + "\n")
        sha = self.commit(self.other, words)
        self.git(self.other, "push", "-q", "origin", "main")
        return sha[:7]

    def heads_up_world(self):
        """B collides with main once A merged; its agent's turn and what was typed to it, both faked."""
        import shepherdr_task.heads_up as hu
        import shepherdr_task.news as news
        a, b = self.task(1, "A"), self.task(2, "B")
        self.merge_first(a)
        sent, rests = [], []
        self.patch(news, "news_send", lambda address, text, check=True: (sent.append((address, text)), True)[1])
        self.patch(hu, "resting", lambda s, t: {"address": f"t{t['id']}"} if rests and rests[-1] else None)
        return b, sent, rests

    def test_one_move_of_main_is_one_heads_up_however_many_ticks_see_it(self):
        # dmalis/shepherdr#533: the same move marked twice (finish() run again, a second tick) is still one notice,
        # given at its agent's next turn end, never typed mid-turn
        b, sent, rests = self.heads_up_world()
        report = {}
        for _ in range(3):
            b["base_moved"] = 1
            self.tick.heads_up(self.store, b, report)
        self.assertEqual(sent, [])  # mid-turn: kept for its turn end
        self.assertTrue(b.get("heads_up"))
        rests.append(True)
        for _ in range(3):
            self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][0], "t2")
        self.assertNotIn("heads_up", b)
        self.assertEqual(report["collides"], ["SHEP-2"])

    def test_two_moves_before_its_agent_acts_leave_one_heads_up_naming_the_newest(self):
        # dmalis/shepherdr#533: "A1: safe push" collided, then "Suggestions only when useful" merged 39 s later
        # without touching those files: the worker got the same notice twice, both naming the older main
        b, sent, rests = self.heads_up_world()
        report = {}
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        newest = self.move_main("Suggestions only when useful (#523)")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(sent, [])
        rests.append(True)
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)
        self.assertIn(f"main moved on to {newest} Suggestions only when useful (#523)", sent[0][1])
        self.assertIn("now conflicts with your branch task/2", sent[0][1])
        self.assertIn("app.txt", sent[0][1])
        # told, and a later move that leaves the same collision says nothing new while it hasn't rebased yet
        self.move_main("Another unrelated one (#524)")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)
        self.assertNotIn("heads_up", b)
        # a move that collides anew (another file, other commits) is a new notice
        self.write(b["worktree"], "other.txt", "mine\n")
        self.commit(b["worktree"], "task 2 more")
        self.move_main("Touches other.txt again (#525)")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 2)
        self.assertIn("other.txt", sent[1][1])

    def test_a_paused_tasks_heads_up_waits_for_its_resume(self):
        # dmalis/shepherdr#756: main moved under a task the person paused; told then, its agent took a turn, which ended
        # the pause (agents.carried_on) and put it back under Needs you all night. Kept on the task till it resumes.
        import shepherdr_task.ghnews as ghnews
        import shepherdr_task.heads_up as hu
        b, sent, _ = self.heads_up_world()
        self.patch(hu, "resting", ghnews.resting)  # the real rule: its agent rests, its turn over
        self.patch(ghnews, "workers", lambda s, t: [{"address": "t2", "status": "idle"}])
        b.update(stopped_by="you", stopped_why="Stopped by you", stopped_at=1, stopped_turns={"t2": 3})
        report = {}
        for _ in range(2):
            b["base_moved"] = 1
            self.tick.heads_up(self.store, b, report)
        self.assertEqual(sent, [])  # never to its agent while paused
        self.assertTrue(b.get("heads_up"))  # kept with the task, said on its card (service/model.ts stopped_kept)
        self.assertEqual(b["stopped_by"], "you")
        self.assertNotIn("collides", report)
        self.commands.clear_stopped(b)  # resumed: the person's message or Resume
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][0], "t2")
        self.assertIn("now conflicts with your branch task/2", sent[0][1])
        self.assertNotIn("heads_up", b)

    def test_a_kept_heads_up_goes_once_its_agent_rebased_or_the_task_left_working(self):
        b, sent, rests = self.heads_up_world()
        report = {}
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertTrue(b.get("heads_up"))
        # it rebased mid-turn on its own: nothing left to say at its turn end
        self.git(b["worktree"], "fetch", "-q", "origin")
        subprocess.run(["git", "-C", b["worktree"], "rebase", "origin/main"], capture_output=True)
        self.write(b["worktree"], "app.txt", "title\nB\nend\n")
        self.git(b["worktree"], "add", "-A")
        subprocess.run(["git", "-C", b["worktree"], "-c", "core.editor=true", "rebase", "--continue"], capture_output=True,
                       env={**os.environ, "GIT_EDITOR": "true", "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                            "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"})
        self.assertIsNone(self.github.collision(self.store, b))
        rests.append(True)
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(sent, [])
        self.assertNotIn("heads_up", b)
        # said ready meanwhile: ready and its pull request's news say the rest
        b["heads_up"], b["state"] = {"at": 1}, "ready"
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(sent, [])
        self.assertNotIn("heads_up", b)

    def test_a_kept_heads_up_names_the_base_as_fetched_when_it_goes_and_never_waits_in_the_held_queue(self):
        # review of #533: a move with no marker of its own here (merged elsewhere) before its turn ends is still named,
        # and a notice that can't go yet (the person writes to its agent) stays on the task, replaced, never queued
        import shepherdr_task.news as news
        b, sent, rests = self.heads_up_world()
        report = {}
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        newest = self.move_main("Merged from another machine (#530)")
        busy = []
        self.patch(news, "news_send", lambda address, text, check=True: bool(busy) and (sent.append((address, text)), True)[1])
        self.patch(news, "hold", lambda *a, **k: self.fail("a heads-up never waits in the held queue"))
        rests.append(True)
        self.tick.heads_up(self.store, b, report)  # the person is writing to it: not now
        self.assertEqual(sent, [])
        self.assertTrue(b.get("heads_up"))
        newer = self.move_main("Yet another (#531)")
        busy.append(True)  # the next tick, seconds later
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)
        self.assertNotIn(newest, sent[0][1])
        self.assertIn(f"main moved on to {newer} Yet another (#531)", sent[0][1])

    def test_a_collision_told_before_533_is_not_told_again(self):
        # its mark from before (the base's newest commit, then the files): the same files are the same collision
        b, sent, rests = self.heads_up_world()
        self.git(self.main, "fetch", "-q", "origin")
        then = self.git(self.main, "rev-parse", "origin/main")
        b["collides"] = f"{then}:app.txt"  # told with main at `then`, its collision in app.txt
        self.move_main("Unrelated (#526)")
        b["base_moved"], report = 1, {}
        rests.append(True)
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(sent, [])
        self.assertNotIn("heads_up", b)
        # review of #533: a new change in the same file is a new collision, told
        self.write(self.other, "app.txt", "title\nmain again\nend\n")
        self.commit(self.other, "Main changes the line again (#527)")
        self.git(self.other, "push", "-q", "origin", "main")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)
        self.assertIn("Main changes the line again (#527)", sent[0][1])
        b["collides"] = f"{then}:other.txt"  # another set of files: another collision
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        # layer 10d part 6 (Feedback b31508bb21): told once with its branch as it is: nothing more until it moves
        self.assertEqual(len(sent), 1)
        self.write(b["worktree"], "notes.txt", "more\n")   # its branch moved since: another collision is told
        self.commit(b["worktree"], "task 2 more")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 2)

    def test_a_paused_task_hears_one_heads_up_however_many_merges_follow(self):
        """Layer 10d part 6 (Feedback b31508bb21): a task its Assistant paused keeps its branch as it was; each merge
        after the first heads-up widens the collision but tells it nothing new. Once its branch moves (it resumed
        and committed), a collision is told again."""
        b, sent, rests = self.heads_up_world()
        rests.append(True)
        self.write(b["worktree"], "other.txt", "mine\n")   # its own other.txt too, before the pause
        self.commit(b["worktree"], "task 2 other")
        b["base_moved"], report = 1, {}
        self.tick.heads_up(self.store, b, report)
        n = len(sent)
        self.assertEqual(n, 1)
        for i in range(3):   # paused now: main moves on three times, each into its files
            self.move_main(f"Wave {i} (#60{i})")
            b["base_moved"] = 1
            self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), n, "nothing more while its branch stays as it was")
        self.assertNotIn("heads_up", b)
        self.write(b["worktree"], "notes.txt", "resumed\n")   # resumed: it commits again
        self.commit(b["worktree"], "task 2 resumes")
        self.move_main("Wave 3 (#603)")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), n + 1)
        self.assertIn("Wave 3 (#603)", sent[-1][1])

    def test_main_changing_its_files_cleanly_is_an_early_word_once(self):
        """Layer 10d part 6 (Feedback d298e729b5): a merge that still merges cleanly but changed a file the branch
        changes too is told once, before the final checks; a merge into other files says nothing."""
        import shepherdr_task.heads_up as hu
        b, sent, rests = self.heads_up_world()
        rests.append(True)
        self.write(b["worktree"], "app.txt", "title\nA\nend\n")   # B takes main's line: no collision left
        self.commit(b["worktree"], "task 2 takes main's line")
        self.write(self.other, "list.txt", "one\ntwo\nthree\nfour\nfive\n")   # a list on main
        self.commit(self.other, "Seed the list (#700)")
        self.git(self.other, "push", "-q", "origin", "main")
        self.git(self.main, "fetch", "-q", "origin")
        self.git(b["worktree"], "merge", "-q", "-X", "theirs", "-m", "take main", "origin/main")   # main is in its branch now
        report = {}
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(sent, [], "its base is in its branch: nothing to say")
        self.write(self.other, "list.txt", "zero\none\ntwo\nthree\nfour\nfive\n")   # main edits the top
        self.commit(self.other, "List starts at zero (#701)")
        self.git(self.other, "push", "-q", "origin", "main")
        self.write(b["worktree"], "list.txt", "one\ntwo\nthree\nfour\nfive\nsix\n")   # the branch the bottom
        self.commit(b["worktree"], "task 2 adds six")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1)
        self.assertIn("changed files your branch task/2 changes too: list.txt. It still merges cleanly.", sent[0][1])
        self.assertIn("List starts at zero (#701)", sent[0][1])
        self.assertEqual(report.get("overlaps"), ["SHEP-2"])
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1, "told once")
        self.move_main("Unrelated (#702)", name="far.txt")
        b["base_moved"] = 1
        self.tick.heads_up(self.store, b, report)
        self.assertEqual(len(sent), 1, "a merge into other files says nothing")
        self.assertIsNone(hu.status_words(self.store, b), "clean: status adds nothing")

    def test_status_says_a_collision_while_it_stands(self):
        """Layer 10d part 6 (Feedback af6bebb92f): mid-turn, every status says the branch conflicts with its base as
        last fetched, so the rebase comes before the final checks, not at ready."""
        import shepherdr_task.heads_up as hu
        b, _, _ = self.heads_up_world()
        self.git(self.main, "fetch", "-q", "origin")
        self.assertEqual(hu.status_words(self.store, b),
                         "Your branch conflicts with origin/main now (app.txt): rebase before your final checks; ready "
                         "refuses it.")
        self.assertIsNone(hu.status_words(self.store, {**b, "state": "ready"}))

    def test_the_brief_and_the_assistant_say_so(self):
        t = self.task(1, "A")
        line = self.launch.closing_line(self.store, t)
        self.assertIn("before ready, fetch and rebase your branch onto main's newest", line)
        self.assertIn("git rebase origin/main", line)
        self.assertNotIn("rebase your branch", self.launch.closing_line(self.store, {**t, "mode": "here"}))
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            words = f.read()
        self.assertIn("With worktrees, tasks run in parallel by default, also when they touch the same files or screens", words)
        self.assertIn("`--after` is only for a task that needs another's result first", words)
        self.assertIn("it can't begin without that finished code (it extends it), or it is a release", words)  # #1551
        self.assertIn("Needing a small piece from another task (a function's name and exit codes, a file format, a route's shape) is no reason to wait", words)
        self.assertIn("with `--after` only for a real dependency or a release", words)
        self.assertNotIn('--prompt "<the full prompt>" --after "$A" --folder', words)  # the example no longer chains a small need
        self.assertIn("that fix round is the accepted price", words)
        self.assertNotIn("as parallel edits there conflict at merge", words)
        self.assertIn("tasks touching different files run in parallel", words)


class ChecksWait(unittest.TestCase):
    """dmalis/shepherdr#42: a Ready task whose checks still run says what it waits for ("Waiting for GitHub's checks · 1
    of 2 passed · about 8 min"), never "Merging" while nothing merges; the same words as core/checks-wait.js
    (core/checks-wait.cases.json). The tick keeps each check and its usual time from earlier pull requests."""

    MIN = 60000

    def setUp(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import agents, checkwait
        self.cw, self.agents = checkwait, agents

    def ms(self, task):
        pr = dict(task["pr"])
        def scale(v):  # minutes; kept as text too: then text in ms
            if isinstance(v, str):
                try:
                    return str(int(float(v) * self.MIN))
                except ValueError:
                    return v
            return v * self.MIN
        if "runs" in pr:
            pr["runs"] = [{**r, **{k: scale(r[k]) for k in ("at", "end", "typ") if r.get(k)}} for r in pr["runs"]]
        if (pr.get("runs_cut") or {}).get("qa"):
            pr["runs_cut"] = {**pr["runs_cut"], "qa": scale(pr["runs_cut"]["qa"])}
        return {**task, "pr": pr}

    def utc(self):
        """The cases' clock times are read in UTC, as core/checks-wait.test.js reads them."""
        was = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        time.tzset()

        def back():
            if was is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = was
            time.tzset()
        self.addCleanup(back)

    def test_the_shared_cases(self):
        self.utc()
        with open(os.path.join(ROOT, "core", "checks-wait.cases.json")) as f:
            cases = json.load(f)["cases"]
        for c in cases:
            with self.subTest(c["name"]):
                self.assertEqual(self.cw.line(self.ms(c["task"]), c["now"] * self.MIN), c["line"])

    def test_a_check_queued_for_a_runner_is_queued_not_running(self):
        """dmalis/shepherdr#1138, from a real pull request's gh pr view rows: GitHub gives a job queued for a runner a
        start time already (startedAt is when it was queued). It reads as queued since then, never as running: the
        summary job `check` queued for 17 min and then ran 6 s read "“check” is taking longer than usual · 18 min so
        far, usually 1"."""
        self.utc()
        at = lambda hm: self.cw._ms(f"2026-12-05T{hm}Z")  # noqa: E731
        earlier = {"id": 1, "ready_at": 1, "merged": True, "pr": {"repo": "o/r", "runs": [
            {"n": "check", "s": "passed", "at": at("10:00:00"), "end": at("10:00:06")}]}}
        task = {"id": 9, "state": "ready", "pr": {"repo": "o/r", "checks": "running", "wait": "Checks running"}}
        s = types.SimpleNamespace(data={"tasks": [earlier, task]}, dirty=False)
        url = "https://github.com/o/r/actions/runs/47577425640/job/"
        v = {"statusCheckRollup": [
            {"__typename": "CheckRun", "name": "the test gate", "status": "COMPLETED", "conclusion": "SUCCESS",
             "startedAt": "2026-12-05T22:32:01Z", "completedAt": "2026-12-05T22:33:41Z", "detailsUrl": url + "1"},
            {"__typename": "CheckRun", "name": "check", "status": "QUEUED", "conclusion": "",
             "startedAt": "2026-12-05T22:45:26Z", "completedAt": "0001-01-01T00:00:00Z", "detailsUrl": url + "2"}]}
        self.cw.keep(s, task, v)
        self.assertEqual([(r["n"], r["s"]) for r in task["pr"]["runs"]], [("the test gate", "passed"), ("check", "queued")])
        self.assertEqual(task["pr"]["runs"][1]["at"], at("22:45:26"))  # when GitHub queued it
        self.assertEqual(self.cw.line(task, at("23:02:20")),
                         "Waiting for GitHub's checks · 1 passed, 1 queued at GitHub since 22:45")
        # it starts: from its real start on, and only then can it be slow
        v["statusCheckRollup"][1].update(status="IN_PROGRESS", startedAt="2026-12-05T23:02:28Z")
        self.cw.keep(s, task, v)
        self.assertEqual(task["pr"]["runs"][1]["s"], "running")
        self.assertEqual(self.cw.line(task, at("23:02:30")), "Waiting for GitHub's checks · 1 of 2 passed · almost done")
        # a commit status pending from another CI can't say queued or running: running from when it was set, as before
        self.assertEqual(self.cw._state({"context": "ci/x", "state": "PENDING", "startedAt": "2026-12-05T22:45:26Z"}), "running")
        self.assertEqual(self.cw._state({"context": "ci/x", "state": "PENDING"}), "queued")

    def test_queued_checks_past_the_kept_rows_still_count(self):
        """dmalis/shepherdr#1138: past MOST rows, how many of the open ones that didn't fit are queued (runs_cut q)."""
        task = {"id": 9, "state": "ready", "pr": {"repo": "o/r", "checks": "running", "wait": "Checks running"}}
        s = types.SimpleNamespace(data={"tasks": [task]}, dirty=False)
        self.utc()
        rows = [{"name": f"job {i}", "status": "QUEUED", "startedAt": "2026-12-05T22:45:00Z"} for i in range(35)]
        rows.append({"name": "job old", "status": "QUEUED", "startedAt": "2026-12-05T22:25:00Z"})  # past the kept rows
        self.cw.keep(s, task, {"statusCheckRollup": rows + [{"name": "build", "status": "IN_PROGRESS", "startedAt": "2026-12-05T22:44:00Z"}]})
        self.assertEqual(task["pr"]["runs_cut"], {"o": 37 - self.cw.MOST, "q": 37 - self.cw.MOST, "qa": self.cw._ms("2026-12-05T22:25:00Z")})
        self.assertEqual(self.cw.line(task, self.cw._ms("2026-12-05T22:50:00Z")),
                         "Waiting for GitHub's checks · 0 passed, 1 running, 36 queued at GitHub since 22:25")

    def test_a_queue_behind_a_required_check_not_shown_yet(self):
        """dmalis/shepherdr#1138: merging by itself, github.merge_checks() keeps only the required check, which GitHub
        doesn't show until the jobs it needs ran: the optional ones it left out still show, queued since when."""
        self.utc()
        task = {"id": 9, "state": "ready", "auto_merge": "auto", "pr": {"repo": "o/r", "checks": "running", "wait": "Checks running"}}
        s = types.SimpleNamespace(data={"tasks": [task]}, dirty=False)
        rows = [{"name": "build", "status": "COMPLETED", "conclusion": "SUCCESS", "startedAt": "2026-12-05T22:40:00Z", "completedAt": "2026-12-05T22:41:00Z"},
                {"name": "tests", "status": "QUEUED", "startedAt": "2026-12-05T22:41:00Z"},
                {"name": "lint", "status": "COMPLETED", "conclusion": "FAILURE"}]  # red: merge_checks keeps it, never left out
        v = {"statusCheckRollup": [rows[2]], "optional_checks": ["build", "tests"], "all_checks": rows, "runs_pending": True}
        self.cw.keep(s, task, v)
        self.assertEqual([(r["n"], r["s"]) for r in task["pr"]["runs"]], [("lint", "failed"), ("build", "passed"), ("tests", "queued")])
        task["pr"]["runs"].pop(0)
        self.assertEqual(self.cw.line(task, self.cw._ms("2026-12-05T22:50:00Z")),
                         "Waiting for GitHub's checks · 1 passed, 1 queued at GitHub since 22:41")

    def test_a_queued_check_with_no_time_is_queued_since_first_seen(self):
        """dmalis/shepherdr#1138: GitHub gave no time (startedAt unset): since the tick first saw it queued, kept."""
        self.utc()
        task = {"id": 9, "state": "ready", "pr": {"repo": "o/r", "checks": "running", "wait": "Checks running"}}
        s = types.SimpleNamespace(data={"tasks": [task]}, dirty=False)
        v = {"statusCheckRollup": [{"name": "tests", "status": "QUEUED", "startedAt": "0001-01-01T00:00:00Z"}]}
        first = self.cw._ms("2026-12-05T22:41:00Z")
        with unittest.mock.patch.object(self.cw, "now", return_value=first):
            self.cw.keep(s, task, v)
        with unittest.mock.patch.object(self.cw, "now", return_value=first + 9 * self.MIN):
            s.dirty = False
            self.cw.keep(s, task, v)
            self.assertFalse(s.dirty)
        self.assertEqual(task["pr"]["runs"][0]["at"], first)
        self.assertEqual(self.cw.line(task, first + 9 * self.MIN), "Waiting for GitHub's checks · 0 passed, 1 queued at GitHub since 22:41")

    def test_a_pending_commit_status_has_no_run_time(self):
        """dmalis/shepherdr#1138: a commit status (another CI) says only when it was set, never when a job started: it
        is never taking longer than usual, however long ago it was set."""
        task = {"id": 9, "state": "ready", "pr": {"repo": "o/r", "checks": "running", "wait": "Checks running"}}
        s = types.SimpleNamespace(data={"tasks": [task]}, dirty=False)
        from shepherdr_task import ghbatch
        row = ghbatch._row({"__typename": "StatusContext", "context": "ci/x", "state": "PENDING", "createdAt": "2026-12-05T22:00:00Z"})
        self.cw.keep(s, task, {"statusCheckRollup": [row]})
        self.assertEqual(task["pr"]["runs"], [{"n": "ci/x", "s": "running"}])
        self.assertEqual(self.cw.line(task, self.cw._ms("2026-12-05T22:40:00Z")), "Waiting for GitHub's checks · 0 of 1 passed")

    def test_ready_wait_says_it_before_merging(self):
        """The seam in agents.ready_wait: merging on its own while checks run is never "Merging" yet."""
        t = {"state": "ready", "auto_merge": "auto", "pr": {"number": 3, "checks": "running", "wait": "Checks running", "runs": [{"n": "check", "s": "running"}]}}
        self.assertEqual(self.agents.ready_wait(t, []), "Waiting for GitHub's checks · 0 of 1 passed")
        self.assertEqual(self.agents.ready_wait({**t, "merge_requested": True}, [{"address": "t1"}]), self.agents.MERGING)

    def test_the_tick_keeps_each_check_and_its_usual_time(self):
        """keep() from gh pr view's rows: names, states and times; a check's usual time is the middle of what it took on
        this repo's earlier pull requests, never another repo's."""
        earlier = lambda i, mins, repo="o/r": {"id": i, "ready_at": i, "merged": True, "pr": {"repo": repo, "runs": [
            {"n": "check", "s": "passed", "at": self.MIN, "end": (mins + 1) * self.MIN}, {"n": "lint", "s": "failed", "at": self.MIN, "end": 2 * self.MIN}]}}
        task = {"id": 9, "state": "ready", "pr": {"repo": "o/r", "checks": "running"}}
        s = types.SimpleNamespace(data={"tasks": [earlier(1, 10), earlier(2, 12), earlier(3, 30), earlier(4, 99, "x/y"), task]}, dirty=False)
        v = {"statusCheckRollup": [
            {"name": "check", "status": "IN_PROGRESS", "startedAt": "2026-11-27T10:00:00Z", "completedAt": "0001-01-01T00:00:00Z", "detailsUrl": "https://example.com/1"},
            {"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS", "startedAt": "2026-11-27T10:00:00Z", "completedAt": "2026-11-27T10:02:00Z"},
            {"context": "deploy", "state": "PENDING"},
            {"name": "docs", "status": "COMPLETED", "conclusion": "SKIPPED"}]}
        self.cw.keep(s, task, v)
        runs = task["pr"]["runs"]
        self.assertEqual([(r["n"], r["s"]) for r in runs], [("check", "running"), ("lint", "passed"), ("deploy", "queued"), ("docs", "skipped")])
        self.assertEqual(runs[0]["typ"], 12 * self.MIN)  # 10, 12, 30: the middle; the other repo's 99 left out
        self.assertNotIn("typ", runs[1])  # lint never passed before: no usual time
        self.assertNotIn("end", runs[0])
        self.assertEqual(runs[0]["u"], "https://example.com/1")
        self.assertEqual(runs[1]["end"] - runs[1]["at"], 2 * self.MIN)
        self.assertTrue(s.dirty)
        s.dirty = False
        self.cw.keep(s, task, v)  # the same again: nothing to write
        self.assertFalse(s.dirty)
        self.cw.keep(s, task, v, missing=True)
        self.assertTrue(task["pr"]["runs_more"])

    def test_more_checks_than_rows_keep_the_failed_one(self):
        """Past MOST rows, the failed and open checks are kept first and the passed ones that didn't fit still count."""
        task = {"id": 9, "state": "ready", "pr": {"repo": "o/r", "checks": "failed", "wait": "Back to its agent to fix"}}
        s = types.SimpleNamespace(data={"tasks": [task]}, dirty=False)
        rows = [{"name": f"job {i}", "status": "COMPLETED", "conclusion": "SUCCESS"} for i in range(40)]
        self.cw.keep(s, task, {"statusCheckRollup": rows + [{"name": "e2e", "status": "COMPLETED", "conclusion": "FAILURE"}]})
        self.assertEqual(len(task["pr"]["runs"]), self.cw.MOST)
        self.assertEqual(task["pr"]["runs"][0]["n"], "e2e")
        self.assertEqual(task["pr"]["runs_cut"], {"p": 41 - self.cw.MOST})
        self.assertEqual(self.cw.line(task, 0), "“e2e” failed · back to its agent to fix")
        # 40 still running: counted from them all, no time left given
        task["pr"].update(checks="running", wait="Checks running")
        self.cw.keep(s, task, {"statusCheckRollup": [{"name": f"job {i}", "status": "IN_PROGRESS"} for i in range(40)]})
        self.assertEqual(task["pr"]["runs_cut"], {"o": 40 - self.cw.MOST})
        self.assertEqual(self.cw.line(task, 0), "Waiting for GitHub's checks · 0 of 40 passed")

    def test_a_new_hand_in_never_shows_the_failure_before(self):
        """The seam in commands (ready on the same pull request): the checks of the commit before are dropped, and a
        failure counts only while the tick sent it back."""
        pr = {"checks": "failed", "wait": "Checks running", "runs_held": True, "runs_cut": {"f": 1},
              "runs": [{"n": "e2e", "s": "failed"}], "runs_more": True}
        self.assertNotIn("failed", self.cw.line({"state": "ready", "pr": pr}, 0))
        self.cw.fresh(pr)
        self.assertEqual(pr, {"checks": "failed", "wait": "Checks running"})
        if True:
            self.assertRegex(__import__("cmdspace").source(), r'pr\["wait"\] = PR_CHECKS_RUNNING\n\s+from \.checkwait import fresh.*\n\s+fresh\(pr\)')

    def test_github_working_out_a_merge_is_not_merging(self):
        """Merging on its own, its checks passed, GitHub still works out whether it can merge: that, not Merging."""
        t = {"state": "ready", "auto_merge": "auto", "pr": {"number": 3, "checks": "passed", "wait": "Waiting for GitHub"}}
        self.assertEqual(self.agents.ready_wait(t, []), "Waiting for GitHub")
        t["pr"].pop("wait")
        self.assertEqual(self.agents.ready_wait(t, []), self.agents.MERGING)

    def test_the_tick_calls_keep(self):
        """The seam in tick.facts: the checks are kept where it reads its pull request's checks."""
        with open(os.path.join(BIN, "shepherdr_task", "tick.py")) as f:
            src = f.read()
        self.assertRegex(src, r"word = checks_state\(v, missing\)\n\s+checkwait\.keep\(s, t, v, missing, held=word == \"failed\" and held_by_base\(s, t, v\)\)")


class HandInAsksNothing(unittest.TestCase):
    """dmalis/shepherdr#42: a task's hand-in either asks the person something (the question tool, Needs you) or asks
    nothing: no "Decisions for you", no suggested replies. The brief says it, and the session note says it again with the
    <hc suggest> form to every new or compacted session of a task's agent (a compacted one once wrote them as a list)."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import reply_note
        self.rn = reply_note

    def test_only_a_tasks_own_agent_hears_it(self):
        worker = {"labels": {"shepherdr.task": "SHOP-1", "shepherdr.role": "worker"}}
        self.assertIn("Later, if you want", self.rn.session_words(worker, True))
        self.assertIn('<hc suggest="…"/>', self.rn.session_words(worker, True))
        self.assertNotIn("<hc suggest", self.rn.session_words(worker, False))
        self.assertEqual(self.rn.session_words({"labels": {"shepherdr.task": "SHOP-1", "shepherdr.role": "reviewer"}}, True), "")
        self.assertEqual(self.rn.session_words({"labels": {}}, True), "")

    def test_suggested_replies_follow_settings(self):
        d = {"everywhere": {"agents": {"suggestions": False}}, "spaces": {"shop": {"agents": {"suggestions": True}}}}
        self.assertTrue(self.rn.suggestions_on("shop", d))
        self.assertFalse(self.rn.suggestions_on("blog", d))
        self.assertTrue(self.rn.suggestions_on("blog", {}))

    def test_the_seams_say_it(self):
        """launch.closing_line (the brief and a takeover) and reactions.agent_note (the session note) carry the words."""
        with open(os.path.join(BIN, "shepherdr_task", "launch.py")) as f:
            launch = f.read()
        self.assertRegex(launch, r"from \.reply_note import HANDIN\n\s+text \+= \" \" \+ HANDIN\n(\s+#.*\n)?\s+return text")
        with open(os.path.join(BIN, "shepherdr_task", "reactions.py")) as f:
            reactions = f.read()
        self.assertIn("own = session_words(k, suggestions_on(space))", reactions)


class StackedTasks(unittest.TestCase):
    """#1403: a task whose base is another task's branch moves onto that branch's base by itself once it merges (squash
    too, its branch deleted on the remote too): its record, its pull request retargeted, only its own commits rebased;
    a conflict goes to its agent; edit --base works on a started task. A real throwaway origin, clone and worktrees."""
    setUp_ = ParallelCollisions.setUp
    patch, git, write, commit = ParallelCollisions.patch, ParallelCollisions.git, ParallelCollisions.write, ParallelCollisions.commit

    def setUp(self):
        self.setUp_()
        import shepherdr_task.stack as stack
        import shepherdr_task.news as news
        self.stack, self.asked, self.sent = stack, [], []
        self.merged_prs = []  # what the fake gh lists for a head branch
        self.patch(stack, "github", lambda s: "o/r")
        self.patch(self.github, "queue_entry", lambda t: None)
        self.patch(self.commands, "mid_turn", lambda s, t: False)
        self.patch(self.commands, "workers", lambda s, t: [{"address": f"t{t['id']}"}])
        self.patch(news, "send_or_hold", lambda address, text, how="send": (self.sent.append((address, text)), True)[1])

        def gh(*args, cwd=None):
            self.asked.append(args)
            if args[:2] == ("pr", "list"):
                return True, json.dumps(self.merged_prs), ""
            return True, "", ""
        self.patch(stack, "gh", gh)

    def stacked_pair(self, child_line="B", child_state="ready", parent_done=True):
        """Task 1 on main (app.txt's middle line "A"), pushed; task 2 on task 1's branch, adding child.txt (and changing
        app.txt's last line when child_line is "conflict"). Task 1 then squash-merges on origin and its branch goes."""
        a = ParallelCollisions.task(self, 1, "A")
        self.git(a["worktree"], "push", "-q", "origin", "task/1")
        wt = os.path.join(self.root, "wt2")
        self.git(self.main, "worktree", "add", "-q", "-b", "task/2", wt, "task/1")
        self.write(wt, "child.txt", child_line + "\n")
        if child_line == "conflict":
            self.write(wt, "app.txt", "title\nA\nchild end\n")
        own = self.commit(wt, "task 2")
        b = {"id": 2, "title": "Task 2", "state": child_state, "mode": "worktree", "worktree": wt, "branch": "task/2",
             "base": "task/1", "base_set": True, "start": a["start"], "agents": [], "head": own}
        self.store.data["tasks"].append(b)
        tip = self.git(self.main, "rev-parse", "task/1")
        a["own"] = a["head"] = tip
        ParallelCollisions.merge_first(self, a, "Task 1 (#11)")
        self.git(self.main, "push", "-q", "origin", "--delete", "task/1")
        if parent_done:
            a["state"], a["merged"] = "done", True
            self.git(self.main, "worktree", "remove", "--force", a["worktree"])
            self.git(self.main, "branch", "-D", "task/1")
        return a, b

    def own_commits(self, b):
        self.git(self.main, "fetch", "-q", "origin")
        return self.git(b["worktree"], "log", "--format=%s", "origin/main..HEAD").splitlines()

    def test_a_ready_task_moves_onto_main_once_its_base_squash_merged(self):
        a, b = self.stacked_pair()
        b["pr"] = {"number": 22, "url": "u", "repo": "o/r"}
        self.git(b["worktree"], "push", "-q", "origin", "task/2")
        self.assertEqual(len(self.own_commits(b)), 2)  # task 1's commit too: squash-merged, not in main as itself
        report = {}
        self.tick.stack_pass(self.store, b, report)
        self.assertEqual((b["base"], b.get("base_set")), ("main", None))
        self.assertEqual(self.own_commits(b), ["task 2"])  # only its own commit, on main's newest
        self.assertEqual(b["head"], self.git(b["worktree"], "rev-parse", "HEAD"))
        self.assertIn(("pr", "edit", "22", "--repo", "o/r", "--base", "main"), self.asked)
        self.assertEqual(self.git(self.origin, "rev-parse", "task/2"), b["head"])  # its pull request got it
        self.assertEqual(report["restacked"][0]["to"], "main")
        self.assertEqual(b["state"], "ready")
        self.assertEqual(self.sent, [])  # resting Ready agent: nothing to do for it
        # once moved, nothing more to do
        report = {}
        self.tick.stack_pass(self.store, b, report)
        self.assertNotIn("restacked", report)

    def test_a_working_task_hears_it_was_moved(self):
        a, b = self.stacked_pair(child_state="running")
        self.tick.stack_pass(self.store, b, {})
        self.assertEqual(self.own_commits(b), ["task 2"])
        self.assertIn("your base branch task/1 merged", self.sent[0][1])
        self.assertIn("Herdr rebased your branch task/2 onto main", self.sent[0][1])

    def test_an_agent_mid_turn_is_told_the_command_and_its_branch_left_alone(self):
        a, b = self.stacked_pair(child_state="running")
        before = self.git(b["worktree"], "rev-parse", "HEAD")
        self.patch(self.commands, "mid_turn", lambda s, t: True)
        self.tick.stack_pass(self.store, b, {})
        self.assertEqual(b["base"], "main")
        self.assertEqual(self.git(b["worktree"], "rev-parse", "HEAD"), before)
        self.assertIn(f"git rebase --onto origin/main {a['own']}", self.sent[0][1])

    def test_a_conflict_goes_back_to_its_agent_and_the_branch_is_untouched(self):
        a, b = self.stacked_pair(child_line="conflict")
        self.write(self.other, "app.txt", "title\nA\nmain end\n")
        self.commit(self.other, "main changes the end")
        self.git(self.other, "push", "-q", "origin", "main")
        before = self.git(b["worktree"], "rev-parse", "HEAD")
        report = {}
        self.tick.stack_pass(self.store, b, report)
        self.assertEqual(report["restacked"][0]["conflict"], ["app.txt"])
        self.assertEqual(self.git(b["worktree"], "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(b["worktree"], "status", "--porcelain"), "")  # the rebase was undone
        self.assertEqual(b["state"], "running")  # back to work with it
        self.assertIn("conflicts in app.txt", self.told[0])
        self.assertIn("git rebase --onto origin/main", self.told[0])

    def test_github_says_it_merged_when_its_task_is_not_here(self):
        a, b = self.stacked_pair(parent_done=False)
        self.store.data["tasks"].remove(a)
        self.merged_prs = [{"number": 11, "state": "MERGED", "isCrossRepository": False, "baseRefName": "main",
                            "headRefOid": a["own"]}]
        self.tick.stack_pass(self.store, b, {})
        self.assertEqual(b["base"], "main")
        self.assertEqual(self.own_commits(b), ["task 2"])
        self.assertEqual(self.stack.merged_base(self.store, b), None)  # main: no more pull request from task/1 matters

    def test_a_merged_branch_still_on_the_remote_stays_a_base(self):
        """A long-lived branch (a develop whose release pull request merged) is never left."""
        a, b = self.stacked_pair(parent_done=False)
        self.store.data["tasks"].remove(a)
        self.git(self.main, "push", "-q", "origin", f"{a['own']}:refs/heads/task/1")
        self.merged_prs = [{"number": 11, "state": "MERGED", "isCrossRepository": False, "baseRefName": "main",
                            "headRefOid": a["own"]}]
        self.assertIsNone(self.stack.merged_base(self.store, b))
        self.merged_prs = [{"number": 12, "state": "OPEN", "isCrossRepository": False, "baseRefName": "main"}] + self.merged_prs
        self.git(self.main, "push", "-q", "origin", "--delete", "task/1")
        self.assertIsNone(self.stack.merged_base(self.store, b))  # one still open from it

    def test_its_task_not_merged_yet_keeps_it_there(self):
        a, b = self.stacked_pair(parent_done=False)
        a["state"] = "ready"
        self.assertIsNone(self.stack.merged_base(self.store, b))
        self.assertFalse(self.stack.stacked({**b, "base_by": "space"}))
        self.assertFalse(self.stack.stacked({**b, "pr": {"from_base": True}}))

    def test_edit_base_on_a_started_task(self):
        a, b = self.stacked_pair(child_state="running")
        args = types.SimpleNamespace(id="2", base="main", title=None, prompt=None, prompt_file=None, after=None, at=None,
                                     in_=None, here=False, worktree=False, space=None, branch=None, pr=None, move_to=None)
        self.patch(self.commands, "set_opts", lambda *a, **k: None)
        self.patch(self.commands, "set_notes", lambda *a, **k: None)
        self.patch(self.commands, "task_tabs", lambda s, t: [])
        self.patch(self.commands, "name_tabs", lambda x: [])
        self.patch(self.commands, "view", lambda s, t, live=None, helpers=(): {**t, "status": t["state"]})
        self.commands.cmd_edit(args)
        self.assertEqual(b["base"], "main")
        self.assertEqual(self.own_commits(b), ["task 2"])
        self.assertIn("It now merges into main; its branch was rebased onto main", self.said[-1][2])
        with self.assertRaises(self.commands.Fail):
            self.commands.set_base(self.store, b, "no-such-branch")
        b["state"] = "done"
        with self.assertRaises(self.commands.Fail):
            self.commands.set_base(self.store, b, "task/x")

    def test_ready_moves_it_first_and_says_what_is_left_on_a_conflict(self):
        a, b = self.stacked_pair(child_line="conflict", child_state="running")
        self.write(self.other, "app.txt", "title\nA\nmain end\n")
        self.commit(self.other, "main changes the end")
        self.git(self.other, "push", "-q", "origin", "main")
        self.patch(self.commands, "ready_words", lambda args: ("Done", None))
        self.patch(self.commands, "review_refusal", lambda s, t, wt: None)
        args = types.SimpleNamespace(id="2", nothing=False, told=None, pr=None, pr_title=None, pr_body=None, draft=False)
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.cmd_ready(args)
        self.assertIn("Your base branch task/1 merged", str(e.exception))
        self.assertIn("git rebase --onto origin/main", str(e.exception))
        self.assertEqual(b["base"], "main")
        self.assertEqual(b["state"], "running")


class PromptAnswered(unittest.TestCase):
    """#45 (dmalis/shepherdr): herdr-core tells a task's Assistant its worker is "blocked (permission)"; once that prompt
    is answered (the chat hook's end/<id>), the Assistant hears it as the task's "working again" line, once, even when
    the tick never saw the wait. hc is never run."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.answered as answered
        import shepherdr_task.news as news
        self.a, self.news = answered, news
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.end = os.path.join(self.tmp, "end")
        os.makedirs(self.end)
        for name, value in (("END", self.end), ("TOLD", os.path.join(self.tmp, ".answered.json"))):
            p = mock.patch.object(answered, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.claude = {"address": "t3", "state": "live", "labels": {"shepherdr.agent": "claude", "shepherdr.task": "shop#4"}}
        self.working = {"status": "working"}

    def ended(self, id_, how, age_s=1):
        p = os.path.join(self.end, id_)
        with open(p, "w") as f:
            f.write(how + "\n")
        t = time.time() - age_s
        os.utime(p, (t, t))

    def test_first_look_only_notes_what_was_there(self):
        self.ended("t3.1.1", "Allowed on the web")
        self.assertIsNone(self.a.prompt_answered({}, self.working, [self.claude]))
        self.assertIsNone(self.a.prompt_answered({}, self.working, [self.claude]))

    def test_an_answer_is_told_once(self):
        self.a.prompt_answered({}, self.working, [self.claude])  # first look
        self.ended("t3.2.2", "Allowed on the web")
        self.assertEqual(self.a.prompt_answered({}, self.working, [self.claude]), "its prompt was answered Yes on the web")
        self.assertIsNone(self.a.prompt_answered({}, self.working, [self.claude]))
        self.ended("t3.3.3", "Declined or interrupted in the terminal")
        self.assertEqual(self.a.prompt_answered({}, self.working, [self.claude]), "its prompt was declined or interrupted in the terminal")

    def test_only_its_own_agents_fresh_answers_while_it_works(self):
        self.a.prompt_answered({}, self.working, [self.claude])
        self.ended("t9.1.1", "Allowed on the web")              # another task's agent: left for it
        self.ended("t3.1.1", "Allowed on the web", age_s=900)    # older than FRESH_MS: no news
        self.ended("t3.2.2", "Agent stopped")                    # nobody answered it
        self.assertIsNone(self.a.prompt_answered({}, self.working, [self.claude]))
        self.assertEqual(self.a.prompt_answered({}, self.working, [dict(self.claude, address="t9")]), "its prompt was answered Yes on the web")
        # needing you again (or ready) says so itself; the answer waits for it to be back at work
        self.ended("t3.4.4", "Answered in the terminal")
        self.assertIsNone(self.a.prompt_answered({}, {"status": "needs"}, [self.claude]))
        self.assertEqual(self.a.prompt_answered({}, self.working, [self.claude]), "its prompt was answered in the terminal")
        # Claude's log showed the tool ran (hooks/ask-end.py): Yes
        self.ended("t3.5.5", "Allowed in the terminal")
        self.assertEqual(self.a.prompt_answered({}, self.working, [self.claude]), "its prompt was answered Yes in the terminal")

    def test_a_codex_agent_was_never_told_blocked(self):
        self.a.prompt_answered({}, self.working, [self.claude])
        codex = dict(self.claude, labels={"shepherdr.agent": "codex"})
        self.ended("t3.1.1", "Allowed on the web")
        self.assertIsNone(self.a.prompt_answered({}, self.working, [codex]))
        self.assertIsNone(self.a.prompt_answered({}, self.working, [self.claude]))

    def test_the_news_line(self):
        s = types.SimpleNamespace(ref=lambda t: "SHOP-4", name=lambda t: '"Fix login"')
        self.assertEqual(self.news.news_line(s, {}, {}, "working-again", "its prompt was answered Yes on the web"),
                         '<shepherdr-news task="SHOP-4" event="working-again">"Fix login" is working again: its prompt was answered Yes on the web</shepherdr-news>')

    def test_seams(self):
        with open(os.path.join(BIN, "shepherdr_task", "news.py")) as f:
            src = f.read()
        self.assertIn("from .answered import prompt_answered", src)
        self.assertIn('lines.append(("working-again", news_line(s, t, v, "working-again", answered)))', src)
        # the hook's words for a prompt answered in the terminal (hooks/ask-hook.sh)
        with open(os.path.join(ROOT, "hooks", "ask-hook.sh")) as f:
            hook = f.read()
        self.assertIn('ended "$(how answered)"', hook)
        self.assertIn('d="${HERDR_APP_HOME:-$HOME/.config/herdr-app}/data/chat-asks"', hook)
