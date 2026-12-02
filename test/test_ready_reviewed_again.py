"""dmalis/shepherdr "Ready vs reviewed, again" (#449 #450 #451 #452 #453 #454 #458 #459 #460 #461 #398 #271 #359 #358):
ready refused work whose HEAD is the commit a round was recorded on. One test per report, each the report's own case,
on a real throwaway git repo and task list on disk (ReadyMergeGit's); hc and gh are never run.

Most reports quote "All N review rounds are used and this task's work (rounds are recorded on X) isn't reviewed": that
text is from before upstream 3.2.20 (#1568: once the rounds are used, ready takes the final commit), and "this task's
work" means ready had lost the HEAD it had just read (#453: its fetch read the list again, upstream #1489, fixed in
3.2.19). These tests pin that both stay fixed for each reported case, with a round still left (so the rounds-used rule
can't hide a head that doesn't match). New here: a rebase onto the base that Herdr asked for (#398) and `reviewed` with
uncommitted changes (#271)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import sys
import unittest

import test_shepherdr_task as H
import task_kit  # noqa: E402
import test_task_delivery  # noqa: E402
import test_task_schedules  # noqa: E402
import test_ready_review as R

sys.path.insert(0, task_kit.BIN)


class ReportedCases(unittest.TestCase):
    G, T = test_task_delivery.ReadyMergeGit, R.ReadyTakesTheReviewedHead
    setUp, patch, git, commit, args, remote = G.setUp, G.patch, G.git, G.commit, G.args, G.remote
    ready_on_disk, ready_args = G.ready_on_disk, G.ready_args
    on_disk, reviewed, ready, stored, refusal = T.on_disk, T.reviewed, T.ready, T.stored, T.refusal

    def taken(self, loc, ref, head):
        t = self.stored(loc, ref)
        self.assertEqual((t["state"], t["head"]), ("ready", head))

    def test_449_one_round_on_head_already_up_to_date_with_origin(self):
        """#449: round 1 recorded on HEAD, branch and worktree on it, clean, up to date with origin/main (fetched)."""
        for rounds in (1, 2):   # its 1 round (all used), and with one still left
            with self.subTest(rounds=rounds):
                self.setUp()
                loc, ref = self.on_disk(rounds=rounds)
                wt = self.task["worktree"]
                head = self.commit(wt, "work", "a.txt")
                self.reviewed(ref)
                self.git(wt, "fetch", "-q", "origin")
                self.git(wt, "rebase", "-q", "origin/main")   # already up to date
                self.ready(ref)
                self.taken(loc, ref, head)

    def test_450_both_rounds_recorded_with_commit_on_the_same_commit(self):
        """#450: round 1 recorded with --commit on the fix commit, round 2 (added) reviewed it and was recorded with
        --commit on the same commit; HEAD is that commit."""
        loc, ref = self.on_disk(rounds=3)
        wt = self.task["worktree"]
        self.commit(wt, "work", "a.txt")
        head = self.commit(wt, "the fix", "a.txt")
        self.reviewed(ref, commit=head[:7])
        self.reviewed(ref, commit=head[:7])
        self.assertEqual([r["head"] for r in self.stored(loc, ref)["reviews"]], [head, head])
        self.ready(ref)
        self.taken(loc, ref, head)

    def test_451_both_rounds_on_head_and_the_main_folder_on_another_commit(self):
        """#451: a worktree task whose HEAD is both recorded rounds' commit; the main folder is on another commit."""
        loc, ref = self.on_disk(rounds=3)
        wt = self.task["worktree"]
        head = self.commit(wt, "work", "a.txt")
        self.reviewed(ref, report="1 major, wrong in the end")
        self.reviewed(ref)
        self.assertEqual([r["head"] for r in self.stored(loc, ref)["reviews"]], [head, head])
        self.commit(self.main, "the main folder moves on", "m.txt")
        self.git(self.main, "push", "-q", "origin", "main")
        self.assertNotEqual(self.git(self.main, "rev-parse", "HEAD"), head)
        self.ready(ref, cwd=self.main)
        self.taken(loc, ref, head)
        self.ready(ref, cwd=wt)
        self.taken(loc, ref, head)

    def test_461_a_no_op_rebase_and_the_project_folder_on_main_at_another_commit(self):
        """#461: round 1 of 1 on HEAD (and with a round left), `git fetch` and `git rebase origin/main` (already up
        to date), the project folder checked out on main at a commit of its own; ready twice."""
        for rounds in (1, 2):
            with self.subTest(rounds=rounds):
                self.setUp()
                loc, ref = self.on_disk(rounds=rounds)
                wt = self.task["worktree"]
                head = self.commit(wt, "work", "a.txt")
                self.reviewed(ref)
                self.git(wt, "fetch", "-q", "origin")
                self.git(wt, "rebase", "-q", "origin/main")
                self.assertEqual(self.git(wt, "rev-parse", "HEAD"), head)
                self.commit(self.main, "the project folder's own commit on main", "m.txt")
                self.ready(ref)
                self.ready(ref)
                self.taken(loc, ref, head)

    def test_452_local_main_ahead_of_origin_with_an_unreviewed_commit(self):
        """#452: local main has an owner's commit origin/main lacks; the task's branch has it too (cut from local main).
        The round on HEAD is what counts, never a range against origin/main."""
        self.commit(self.main, "an owner's commit, not pushed", "o.txt")
        wt = self.task["worktree"]
        self.git(wt, "merge", "-q", "--ff-only", "main")
        self.task["start"] = self.git(wt, "rev-parse", "HEAD")
        loc, ref = self.on_disk(rounds=2)
        self.git(self.main, "push", "-q", "-f", "origin", "main~1:main")   # origin/main without the owner's commit
        self.git(self.main, "fetch", "-q", "origin")
        self.assertEqual(self.git(self.main, "rev-list", "--count", "origin/main..main"), "1")
        head = self.commit(wt, "work", "a.txt")
        self.reviewed(ref)
        self.ready(ref)
        self.taken(loc, ref, head)

    def test_453_ready_s_fetch_reads_the_list_again_and_keeps_its_head(self):
        """#453: ready reads HEAD, own_work changes nothing (the tick saw the commit already), then its collision check
        fetches with the list let go and reads it again: the head ready read must survive, else 'this task's work'."""
        loc, ref = self.on_disk(rounds=3)
        wt = self.task["worktree"]
        self.commit(wt, "work", "a.txt")
        self.reviewed(ref, report="1 major")
        head = self.commit(wt, "fix", "a.txt")
        self.reviewed(ref)   # round 2 of 3: one left, so only the head can pass it
        self.ready(ref)      # ready() runs own_work first, as the tick does
        self.taken(loc, ref, head)

    def test_454_an_untracked_symlink_and_a_third_round_with_commit(self):
        """#454: round 3 recorded with --commit HEAD, the tree clean apart from an untracked node_modules symlink."""
        loc, ref = self.on_disk(rounds=4)
        wt = self.task["worktree"]
        for n in range(2):
            self.commit(wt, f"step {n}", "a.txt")
            self.reviewed(ref, report="1 major")
        head = self.commit(wt, "fix round 2", "a.txt")
        os.symlink(self.root, os.path.join(wt, "node_modules"))
        self.reviewed(ref, commit=head)
        self.ready(ref)
        self.taken(loc, ref, head)

    def test_458_459_a_clean_round_recorded_with_the_full_sha(self):
        """#458, #459: a clean second (third) round recorded on HEAD by its full 40-character sha."""
        loc, ref = self.on_disk(rounds=5)
        wt = self.task["worktree"]
        for n in range(2):
            self.commit(wt, f"step {n}", "a.txt")
            self.reviewed(ref, report="1 major")
        head = self.commit(wt, "fix", "a.txt")
        self.assertEqual(len(head), 40)
        self.reviewed(ref, commit=head)
        self.ready(ref)
        self.taken(loc, ref, head)

    def test_460_a_base_named_master(self):
        """#460: the repo's base branch is master (origin/master); the round is on the worktree's HEAD."""
        self.git(self.main, "branch", "master", "main")
        self.task["base"] = "master"
        loc, ref = self.on_disk(rounds=2)
        self.git(self.main, "push", "-q", "origin", "master")
        self.commit(self.main, "main is another branch here, ahead", "m.txt")
        wt = self.task["worktree"]
        head = self.commit(wt, "work", "a.txt")
        self.reviewed(ref)
        self.ready(ref)
        self.taken(loc, ref, head)


class RebaseHerdrAskedFor(unittest.TestCase):
    """#398: Herdr said the base moved and to bring it in; the agent rebased. A rebase that leaves the task's own
    changes as reviewed keeps the round; a line changed to resolve a conflict is new code, so with a round left ready
    asks for one of just that, naming the range-diff to review; once the rounds are used it takes it."""
    G, T = test_task_delivery.ReadyMergeGit, R.ReadyTakesTheReviewedHead
    setUp, patch, git, commit, args, remote = G.setUp, G.patch, G.git, G.commit, G.args, G.remote
    ready_on_disk, ready_args = G.ready_on_disk, G.ready_args
    on_disk, reviewed, ready, stored, refusal = T.on_disk, T.reviewed, T.ready, T.stored, T.refusal

    def write(self, cwd, name, text, words):
        with open(os.path.join(cwd, name), "w") as f:
            f.write(text)
        self.git(cwd, "add", name)
        self.git(cwd, "commit", "-q", "-m", words)
        return self.git(cwd, "rev-parse", "HEAD")

    def makefile(self, rounds, theirs):
        """A Makefile on main; the task changes its build line and is reviewed; main then changes `theirs` (a line
        next to it, or the same line) and is pushed; the task's branch now collides with it."""
        self.write(self.main, "Makefile", "all:\n\tbuild\n\ttest\n", "Makefile")
        wt = self.task["worktree"]
        self.git(wt, "merge", "-q", "--ff-only", "main")
        self.task["start"] = self.git(wt, "rev-parse", "HEAD")
        loc, ref = self.on_disk(rounds=rounds)
        reviewed = self.write(wt, "Makefile", "all:\n\tbuild --fast\n\ttest\n", "faster build")
        self.reviewed(ref)
        self.write(self.main, "Makefile", theirs, "main's Makefile change")
        self.git(self.main, "push", "-q", "origin", "main")
        import shepherdr_task.github as github
        import shepherdr_task.store as store
        with store.Store(loc) as s:
            c = github.collision(s, s.find(ref), fetch=True)
        self.assertEqual(c["files"], ["Makefile"])   # what Herdr tells the agent: rebase
        return loc, ref, wt, reviewed

    def rebase(self, wt, resolved):
        self.git(wt, "fetch", "-q", "origin")
        r = H.subprocess.run(["git", "-C", wt, "rebase", "origin/main"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)   # a conflict, as in the report
        with open(os.path.join(wt, "Makefile"), "w") as f:
            f.write(resolved)
        self.git(wt, "add", "Makefile")
        H.subprocess.run(["git", "-C", wt, "rebase", "--continue"], check=True, capture_output=True,
                         env={**os.environ, "GIT_EDITOR": "true"})
        return self.git(wt, "rev-parse", "HEAD")

    def test_a_conflict_on_the_next_line_resolved_keeping_both_keeps_the_round(self):
        loc, ref, wt, _ = self.makefile(rounds=2, theirs="all:\n\tbuild\n\ttest -v\n")
        head = self.rebase(wt, "all:\n\tbuild --fast\n\ttest -v\n")
        self.ready(ref)
        t = self.stored(loc, ref)
        self.assertEqual((t["state"], t["head"]), ("ready", head))

    def test_a_resolution_that_changes_the_task_s_own_line_asks_a_round_of_just_that(self):
        loc, ref, wt, reviewed = self.makefile(rounds=2, theirs="all:\n\tbuild -j4\n\ttest\n")
        head = self.rebase(wt, "all:\n\tbuild -j4 --fast\n\ttest\n")
        msg = self.refusal(ref)
        self.assertIn(f"your final commit {head[:7]} (rounds are recorded on {reviewed[:7]}) isn't reviewed", msg)
        self.assertIn("not on this branch any more (rebased or reset since)", msg)
        old, new = (self.git(wt, "merge-base", c, "origin/main") for c in (reviewed, head))
        self.assertIn(f"git range-diff --creation-factor=100 {old[:7]}..{reviewed[:7]} {new[:7]}..{head[:7]}", msg)
        self.reviewed(ref)   # round 2, of just the resolution
        self.ready(ref)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")

    def test_out_of_rounds_ready_takes_the_resolution(self):
        loc, ref, wt, _ = self.makefile(rounds=1, theirs="all:\n\tbuild -j4\n\ttest\n")
        head = self.rebase(wt, "all:\n\tbuild -j4 --fast\n\ttest\n")
        self.ready(ref)
        t = self.stored(loc, ref)
        self.assertEqual((t["state"], t["head"]), ("ready", head))

    def test_herdr_s_ask_to_rebase_says_what_the_rebase_does_to_the_review(self):
        """#398: "or the main-moved message warns": with a round left, Herdr's ask says a clean replay keeps the round
        and a resolved conflict needs one of just that; out of rounds, or review off, it says nothing of it."""
        import shepherdr_task.github as github
        import shepherdr_task.settings as settings
        import shepherdr_task.store as store
        loc, ref, wt, _ = self.makefile(rounds=2, theirs="all:\n\tbuild -j4\n\ttest\n")
        limits = {"now": (True, 2)}
        self.patch(settings, "review_limits", lambda s, t: limits["now"])
        with store.Store(loc) as s:
            t = s.find(ref)
            c = github.collision(s, t, fetch=True)
            words = github.collision_words(c, s, t)
            self.assertIn("keeps your review round", words)
            self.assertIn("a round of just that", words)
            self.assertNotIn("review", github.collision_words(c))
            for limits["now"] in ((True, 1), (False, 2)):   # its one round used; review off
                self.assertNotIn("review", github.collision_words(c, s, t))

    def test_ready_s_ask_counts_the_brief_s_cap(self):
        """#398 (review): a task added before its brief's cap was read (setting 5, brief "At most 2 review rounds"), two
        rounds used: ready's collision refusal says nothing of another round, as ready then takes it without one."""
        import shepherdr_task.settings as settings
        self.task["prompt"] = "Fix the build. At most 2 review rounds."
        loc, ref, wt, _ = self.makefile(rounds=5, theirs="all:\n\tbuild -j4\n\ttest\n")
        self.reviewed(ref)   # round 2, the brief's last
        limits = lambda s, t: (True, (t.get("set") or {}).get("review_rounds") or 5)   # noqa: E731
        self.patch(settings, "review_limits", limits)
        self.patch(self.commands, "review_limits", limits)
        msg = self.refusal(ref)
        self.assertIn("conflicts with", msg)
        # dmalis/shepherdr#617: the brief's words set no rounds now; its Settings block's 5 win
        self.assertNotIn("review_rounds", self.stored(loc, ref).get("set") or {})

    def test_a_rebase_that_recreates_a_merge_names_a_range_diff_that_shows_its_resolution(self):
        """#398 (review): the branch holds a merge whose conflict was resolved; rebase --rebase-merges re-resolves it
        differently. Plain range-diff skips merges and shows nothing changed: the command ready names shows the new
        resolution."""
        self.write(self.main, "f.txt", "x\n", "f")
        wt = self.task["worktree"]
        self.git(wt, "merge", "-q", "--ff-only", "main")
        self.task["start"] = fork = self.git(wt, "rev-parse", "HEAD")
        loc, ref = self.on_disk(rounds=2)
        self.write(wt, "f.txt", "one\n", "one")
        self.git(wt, "checkout", "-q", "-b", "side", fork)
        self.write(wt, "f.txt", "two\n", "two")
        self.git(wt, "checkout", "-q", "task/1")
        self.assertNotEqual(H.subprocess.run(["git", "-C", wt, "merge", "side"], capture_output=True).returncode, 0)
        with open(os.path.join(wt, "f.txt"), "w") as f:
            f.write("one and two\n")
        self.git(wt, "add", "f.txt")
        self.git(wt, "commit", "-q", "--no-edit")
        reviewed = self.git(wt, "rev-parse", "HEAD")
        self.reviewed(ref)
        self.write(self.main, "g.txt", "elsewhere\n", "main moves on")
        self.git(self.main, "push", "-q", "origin", "main")
        self.git(wt, "fetch", "-q", "origin")
        r = H.subprocess.run(["git", "-C", wt, "rebase", "--rebase-merges", "origin/main"], capture_output=True)
        self.assertNotEqual(r.returncode, 0)   # the merge's conflict again
        with open(os.path.join(wt, "f.txt"), "w") as f:
            f.write("one plus two\n")
        self.git(wt, "add", "f.txt")
        H.subprocess.run(["git", "-C", wt, "rebase", "--continue"], check=True, capture_output=True,
                         env={**os.environ, "GIT_EDITOR": "true"})
        head = self.git(wt, "rev-parse", "HEAD")
        self.assertEqual(self.git(wt, "rev-list", "--merges", "--count", "origin/main..HEAD"), "1")
        msg = self.refusal(ref)
        self.assertIn(f"rounds are recorded on {reviewed[:7]}", msg)
        cmd = msg.split("(git range-diff", 1)[1].split(":", 1)[0]
        self.assertIn("--diff-merges=remerge", cmd)
        self.assertTrue(cmd.rstrip().endswith(f"..{head[:7]}"))
        plain = self.git(wt, "range-diff", *[a for a in cmd.split() if not a.startswith("--")])
        self.assertNotIn("one plus two", plain)   # what the plain range-diff would have shown: nothing of it
        self.assertIn("one plus two", self.git(wt, "range-diff", *cmd.split()))


class ReviewedWithUncommittedChanges(unittest.TestCase):
    """#271: fixes made while the reviewer ran, not committed yet. A plain `reviewed` still refuses (a commit made while
    the reviewer ran would be stamped as reviewed, the review's finding), but it names the one command that records
    the commit the reviewer read: --commit HEAD, the same report; before, the agent had to work that out."""
    G, T = test_task_delivery.ReadyMergeGit, R.ReadyTakesTheReviewedHead
    setUp, patch, git, commit, args, remote = G.setUp, G.patch, G.git, G.commit, G.args, G.remote
    ready_on_disk, ready_args = G.ready_on_disk, G.ready_args
    on_disk, reviewed, ready, stored, refusal = T.on_disk, T.reviewed, T.ready, T.stored, T.refusal

    def test_the_refusal_names_the_command_and_ready_wants_the_committed_fix_reviewed(self):
        import shlex
        loc, ref = self.on_disk(rounds=2)
        wt = self.task["worktree"]
        seen = self.commit(wt, "work", "a.txt")
        report = "1 major: it's wrong"
        with open(os.path.join(wt, "a.txt"), "a") as f:
            f.write("a fix made while the reviewer ran\n")
        with self.assertRaises(self.commands.Fail) as e:
            self.reviewed(ref, report=report)
        msg = str(e.exception)
        self.assertNotIn("reviews", self.stored(loc, ref))
        self.assertIn(f"If it read your HEAD, {seen[:7]}, record it with", msg)
        cmd = msg.split("`")[1]
        self.assertIn(f"--commit {seen[:7]} --report {shlex.quote(report)}", cmd)
        argv = shlex.split(cmd)
        self.assertEqual(argv[1:3], ["reviewed", ref])
        said = self.reviewed(ref, commit=argv[argv.index("--commit") + 1], report=argv[argv.index("--report") + 1])
        self.assertIn(f"for commit {seen[:7]}", said)
        self.assertEqual(self.stored(loc, ref)["reviews"][-1]["head"], seen)
        self.assertEqual(self.stored(loc, ref)["reviews"][-1]["text"], report)
        with self.assertRaises(self.commands.Fail):
            self.ready(ref)   # ready still wants a clean tree
        self.git(wt, "add", "a.txt")
        fix = self.commit(wt, "the fix")
        self.assertIn(f"your final commit {fix[:7]}", self.refusal(ref))   # the fix is reviewed by the next round
        self.reviewed(ref)
        self.ready(ref)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")


class MergedTaskKeepsItsRounds(unittest.TestCase):
    """#359: a task whose pull request merged showed Working, review rounds 0 of 2, after a message: a reply to a
    merged task keeps it Done and keeps its rounds (dmalis/shepherdr#48 since ours-3.2.22-65)."""
    N = test_task_schedules.Next32
    setUp, run_cmd, task, add, begun, change, agent = N.setUp, N.run_cmd, N.task, N.add, N.begun, N.change, N.agent
    tick_at = test_task_schedules.Scheduled.tick_at

    def test_a_reply_keeps_it_done_with_both_rounds(self):
        self.mock.patch.object(self.commands, "review_limits", lambda s, t: (True, 2)).start()
        self.addCleanup(self.mock.patch.stopall)
        self.begun()
        rounds = [{"round": n, "result": "report", "text": "ok", "at": 2, "head": "a" * 40} for n in (1, 2)]
        self.change(state="done", done_at=5, merged=True, reviews=rounds, set={"review_rounds": 2})
        self.live[:] = []
        with self.mock.patch.object(self.commands, "start_again", lambda s, t, space, key=None, argv_json=None, message=None,
                                    **k: ({"address": "t10"}, True)):
            v = self.run_cmd(self.commands.cmd_reply, id="1", text="One more thing.")
        self.assertEqual(v["state"], "done")
        t = self.task(1)
        self.assertEqual((t["state"], t["merged"], len(t["reviews"])), ("done", True, 2))
        shown = self.run_cmd(self.commands.cmd_show, id="1")
        self.assertEqual(shown["state"], "done")
        self.assertEqual(shown["review_rounds"]["used"], 2)

    def test_said_ready_then_merged_its_worktree_removed_then_a_message(self):
        """#359 as reported: two rounds recorded, ready said, its pull request merged and its worktree removed; then a
        message (the coordinator's ask), and the scheduler's ticks: Done and merged, both rounds kept."""
        import shepherdr_task.github as github
        self.mock.patch.object(self.commands, "review_limits", lambda s, t: (True, 2)).start()
        for name, value in (("mid_turn", lambda s, t: False), ("live_agents", lambda key: []), ("live_helpers", lambda key: [])):
            self.mock.patch.object(github, name, value).start()
        self.addCleanup(self.mock.patch.stopall)
        self.begun()
        start = H.subprocess.run(["git", "-C", self.folder, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        rounds = [{"round": n, "result": "report", "text": "ok", "at": 2, "head": "a" * 40} for n in (1, 2)]
        self.change(state="ready", ready_at=3, mode="worktree", worktree=os.path.join(self.folder, "..", "gone-wt"),
                    branch="task/docs", base="main", start=start, reviews=rounds, pr={"number": 398, "repo": "o/r", "url": "https://github.com/o/r/pull/398"})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(1)
            t["merged"] = True   # its pull request merged (pr_news: GitHub said so)
            github.finish(s, t, even_if_busy=True, quiet=True)
        self.tick_at(10 ** 13)
        self.live[:] = []
        with self.mock.patch.object(self.commands, "start_again", lambda s, t, space, key=None, argv_json=None, message=None,
                                    **k: ({"address": "t10"}, True)):
            self.run_cmd(self.commands.cmd_reply, id="1", text="Finish the docs task.")
        self.tick_at(10 ** 13 + 60000)
        t = self.task(1)
        self.assertEqual((t["state"], t["merged"], len(t["reviews"])), ("done", True, 2))
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="1")["review_rounds"]["used"], 2)


class BriefCapsTheRounds(unittest.TestCase):
    """#358: the brief said "At most 2 review rounds", the setting 5: after round 2 and two small commits, ready asked
    for a third. dmalis/shepherdr#617: the Settings block's rounds win over the brief's words (its agent is told so), so
    the brief sets nothing and ready counts the setting's 5: it asks for round 3, as the agent's Settings said."""
    G, T = test_task_delivery.ReadyMergeGit, R.ReadyTakesTheReviewedHead
    setUp, patch, git, commit, args, remote = G.setUp, G.patch, G.git, G.commit, G.args, G.remote
    ready_on_disk, ready_args = G.ready_on_disk, G.ready_args
    on_disk, reviewed, ready, stored, refusal = T.on_disk, T.reviewed, T.ready, T.stored, T.refusal

    def test_two_rounds_by_the_brief_then_two_commits(self):
        self.task["prompt"] = "Fix the catalog. At most 2 review rounds."
        loc, ref = self.on_disk(rounds=5)
        # the repo's setting 5, unless the task's own set says (as its Settings block reads them)
        self.patch(self.commands, "review_limits", lambda s, t: (True, (t.get("set") or {}).get("review_rounds") or 5))
        wt = self.task["worktree"]
        for n in range(2):
            self.commit(wt, f"step {n}", "a.txt")
            self.reviewed(ref, report="2 nits")
        self.commit(wt, "catalog version bump", "a.txt")
        self.commit(wt, "the reviewer's two wording nits", "a.txt")
        msg = self.refusal(ref)
        self.assertIn("isn't reviewed", msg)
        t = self.stored(loc, ref)
        self.assertNotEqual(t["state"], "ready")
        self.assertNotIn("review_rounds", t.get("set") or {})


if __name__ == "__main__":
    unittest.main()
