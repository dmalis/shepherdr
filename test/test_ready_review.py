"""dmalis/shepherdr "Ready refuses reviewed work" (#388): a round recorded on the commit that is HEAD always satisfies
ready, one case per report folded into #388; ready's refusal names the commit it checked and the one the newest round is
on; the brief says plainly which commit `reviewed --commit` names. A real throwaway git repo and task list on disk
(ReadyMergeGit's); hc and gh are never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import shutil
import sys
import unittest

import task_kit  # noqa: E402
import test_task_delivery  # noqa: E402

sys.path.insert(0, task_kit.BIN)


class ReadyTakesTheReviewedHead(unittest.TestCase):
    G = test_task_delivery.ReadyMergeGit
    setUp, patch, git, commit, args, remote = G.setUp, G.patch, G.git, G.commit, G.args, G.remote
    ready_on_disk, ready_args = G.ready_on_disk, G.ready_args

    def on_disk(self, rounds):
        self.loc, ref = self.ready_on_disk(rounds=rounds)
        return self.loc, ref

    def reviewed(self, ref, commit=None, report="no findings"):
        self.commands.cmd_reviewed(self.args(id=ref, folder=self.main, report=report, commit=commit))
        return self.said[-1]

    def ready(self, ref, cwd=None):
        """ready from cwd, after the scheduler's tick saw the branch's newest commit (as every 15 s for real): ready's
        own_work then changes nothing, and its fetch reads the list again (upstream #1488, #1489)."""
        import shepherdr_task.github as github
        import shepherdr_task.store as store
        with store.Store(self.loc) as s:
            github.own_work(s, s.find(ref))
        here = os.getcwd()
        os.chdir(cwd or self.main)
        try:
            self.commands.cmd_ready(self.ready_args(ref))
        finally:
            os.chdir(here)

    def stored(self, loc, ref):
        import shepherdr_task.store as store
        with store.Store(loc, write=False) as s:
            return dict(s.find(ref))

    def refusal(self, ref):
        with self.assertRaises(self.commands.Fail) as e:
            self.ready(ref)
        return str(e.exception)

    def test_a_round_on_head_without_commit_is_taken_twice_in_a_row(self):
        """#389, #394, #396: `reviewed` with no --commit (it records HEAD), nothing committed after, ready twice."""
        loc, ref = self.on_disk(rounds=2)
        wt = self.task["worktree"]
        self.commit(wt, "work", "a.txt")
        self.reviewed(ref, report="2 majors")
        head = self.commit(wt, "fix round 1", "a.txt")
        self.assertIn(f"for commit {head[:7]}", self.reviewed(ref))
        self.ready(ref)
        self.ready(ref)  # a second ready of a Ready task
        t = self.stored(loc, ref)
        self.assertEqual((t["state"], t["head"]), ("ready", head))

    def test_a_base_branch_gone_from_origin_still_takes_the_reviewed_head(self):
        """#389: the task's base branch no longer exists on origin, its local copy older than the branch's start."""
        old = self.git(self.main, "rev-parse", "HEAD")
        self.git(self.main, "branch", "feature")
        self.task.update(base="feature", base_set=True)
        loc, ref = self.on_disk(rounds=2)
        self.git(self.main, "push", "-q", "origin", "feature")
        self.git(self.main, "push", "-q", "origin", "--delete", "feature")
        self.git(self.main, "fetch", "-q", "--prune", "origin")
        self.assertEqual(self.git(self.main, "rev-parse", "feature"), old)
        wt = self.task["worktree"]
        head = self.commit(wt, "work", "a.txt")
        self.reviewed(ref)
        self.ready(ref)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")
        self.assertEqual(self.stored(loc, ref)["head"], head)

    def test_several_rounds_on_one_commit_any_of_them_counts(self):
        """#390 (upstream #1488): rounds on A, B, C, then a clean one on C again, a round still left: C is taken."""
        loc, ref = self.on_disk(rounds=5)
        wt = self.task["worktree"]
        for n in range(3):
            self.commit(wt, f"step {n}", "a.txt")
            self.reviewed(ref, report=f"round {n + 1}: 1 major")
        head = self.git(wt, "rev-parse", "HEAD")
        self.reviewed(ref, commit=head[:8], report="no findings")  # a short sha, as people type it
        t = self.stored(loc, ref)
        self.assertEqual([r["head"] for r in t["reviews"]][-2:], [head, head])
        self.ready(ref)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")

    def test_ready_from_the_main_folder_or_the_worktree_after_a_no_op_rebase(self):
        """#391, #399: origin/main merged in before the round, a rebase onto origin/main that changes nothing, then
        ready from the main folder and from the worktree."""
        loc, ref = self.on_disk(rounds=2)
        wt = self.task["worktree"]
        self.commit(wt, "work", "a.txt")
        self.commit(self.main, "someone else's merge", "b.txt")
        self.git(self.main, "push", "-q", "origin", "main")
        self.git(wt, "fetch", "-q", "origin")
        self.git(wt, "merge", "-q", "--no-edit", "origin/main")
        head = self.git(wt, "rev-parse", "HEAD")
        self.reviewed(ref)
        self.git(wt, "rebase", "-q", "--rebase-merges", "origin/main")  # already on it: nothing moves
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), head)
        self.ready(ref, cwd=self.main)
        self.ready(ref, cwd=wt)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")

    def test_a_hand_in_never_tells_its_review_as_passed_when_it_wasnt(self):
        """dmalis/shepherdr#775: its reviewer's report had no Verdict line, so Shepherdr recorded no verdict. A summary or
        details saying it passed are refused, nothing handed in; its review told as recorded is taken."""
        loc, ref = self.on_disk(rounds=2)
        self.commit(self.task["worktree"], "work", "a.txt")
        self.reviewed(ref, report="looked fine")
        for summary, details in (("Claude Code: passed with no findings.", None), ("Done.", "- The review passed it.")):
            a = self.ready_args(ref)
            a.summary, a.details = summary, details
            with self.assertRaises(self.commands.Fail) as e:
                self.commands.cmd_ready(a)
            self.assertIn("Nothing was handed in", str(e.exception))
            self.assertIn("ended without a verdict", str(e.exception))
            self.assertNotEqual(self.stored(loc, ref)["state"], "ready")
        self.ready(ref)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")

    def test_a_report_with_a_minor_left_is_still_a_reviewed_head(self):
        """#397: the round's report text never counts, only the commit it is on."""
        loc, ref = self.on_disk(rounds=2)
        self.commit(self.task["worktree"], "work", "a.txt")
        self.reviewed(ref, report="1 minor left: a test's comment overclaims; no blocker or major")
        self.ready(ref)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")

    def test_the_refusal_names_the_commit_it_checked_and_the_one_reviewed(self):
        """#388, #397: with a round left, a round recorded on an older commit (--commit the reviewed one, a fix after)
        is refused, naming HEAD, where it is, and the newest round's commit; reviewed said so when it recorded it."""
        loc, ref = self.on_disk(rounds=2)
        wt = self.task["worktree"]
        seen = self.commit(wt, "work", "a.txt")
        head = self.commit(wt, "fix", "a.txt")
        said = self.reviewed(ref, commit=seen)
        self.assertIn(f"for commit {seen[:7]}", said)
        self.assertIn(f"newer than it: {head[:7]}", said)
        msg = self.refusal(ref)
        self.assertIn(f"your final commit {head[:7]} (rounds are recorded on {seen[:7]}) isn't reviewed", msg)
        self.assertIn(f"Ready checked your HEAD, {head[:7]} in {wt}: the newest round (round 1) is on {seen[:7]}, "
                      "1 commit before it.", msg)
        self.assertIn("record the round right after the review, before you commit any fix", msg)
        self.assertNotIn("this task's work", msg)
        self.reviewed(ref)  # round 2, on HEAD
        self.ready(ref)
        self.assertEqual(self.stored(loc, ref)["state"], "ready")

    def test_a_head_ready_cannot_read_is_said_as_that(self):
        """#388: an unreadable HEAD was read as "" and refused as "this task's work isn't reviewed"."""
        loc, ref = self.on_disk(rounds=2)
        wt = self.task["worktree"]
        self.commit(wt, "work", "a.txt")
        self.reviewed(ref)
        real = self.commands.git
        self.patch(self.commands, "git", lambda cwd, *a: (False, "", "fatal: not a git repository")
                   if cwd == wt and a == ("rev-parse", "HEAD") else real(cwd, *a))
        msg = self.refusal(ref)
        self.assertIn("couldn't read", msg)
        self.assertIn("fatal: not a git repository", msg)
        self.assertNotIn("isn't reviewed", msg)

    def test_a_worktree_gone_is_said_as_that_not_as_unreviewed(self):
        """#388: with its worktree folder gone, ready said "this task's work isn't reviewed"."""
        loc, ref = self.on_disk(rounds=2)
        wt = self.task["worktree"]
        self.commit(wt, "unreviewed work", "a.txt")
        import shepherdr_task.store as store
        with store.Store(loc) as s:
            s.find(ref).update(attention="its agent asked something", fix_requested=1, back=1)
            s.dirty = True
        shutil.rmtree(wt)
        msg = self.refusal(ref)
        self.assertIn("worktree", msg)
        self.assertIn("is gone", msg)
        self.assertNotIn("isn't reviewed", msg)
        t = self.stored(loc, ref)
        self.assertEqual((t["attention"], t["fix_requested"], t["back"]), ("its agent asked something", 1, 1))

    def stacked(self, also_in_base=False):
        """A task on another task's branch (feature), reviewed on HEAD; then that task's work squash-merges into main
        (with also_in_base, main also gets one of this task's own changes) and its task is done."""
        import shepherdr_task.stack as stack
        import shepherdr_task.store as store
        self.patch(stack, "gh", lambda *a, **k: (True, "[]", ""))
        self.patch(self.commands, "mid_turn", lambda s, t: False)
        wt = self.task["worktree"]
        feature = self.commit(wt, "the base task's work", "f.txt")
        self.git(self.main, "branch", "feature", feature)
        self.task.update(base="feature", base_set=True, start=feature)
        parent = {"id": 2, "title": "Base", "state": "done", "merged": True, "mode": "worktree", "branch": "feature",
                  "base": "main", "worktree": os.path.join(self.root, "gone"), "agents": []}
        loc, ref = self.on_disk(rounds=3)
        with store.Store(loc) as s:
            s.data["tasks"].append(parent)
            s.dirty = True
        self.commit(wt, "work", "a.txt")
        reviewed = self.commit(wt, "a shared helper", "d.txt")
        self.reviewed(ref)
        for name, words in [("f.txt", "the base task's work")] + ([("d.txt", "a shared helper")] if also_in_base else []):
            with open(os.path.join(self.main, name), "a") as f:   # its squash merge into main
                f.write(words + "\n")
            self.git(self.main, "add", name)
        self.commit(self.main, "Base (#1)")
        self.git(self.main, "push", "-q", "origin", "main")
        return loc, ref, reviewed

    def test_ready_moving_a_stacked_task_onto_its_merged_base_keeps_the_review(self):
        """#389: its base, another task's branch, merged (squashed) and gone: ready rebases the reviewed commit onto
        the new base itself; Herdr's own clean rebase of the reviewed commit, so the round holds. A commit after it
        still needs a round."""
        loc, ref, reviewed = self.stacked()
        self.ready(ref)
        t = self.stored(loc, ref)
        self.assertEqual((t["state"], t["base"]), ("ready", "main"))
        self.assertNotEqual(t["head"], reviewed)
        self.assertEqual(t["moved_heads"][-1]["from"], reviewed)
        self.commit(self.task["worktree"], "more after the move", "a.txt")
        self.assertIn("isn't reviewed", self.refusal(ref))

    def test_a_move_whose_rebase_drops_a_change_the_base_already_has_keeps_the_review(self):
        """#389 (review): the new base already has one of the task's changes, so ready's rebase drops it: still the
        reviewed work, moved by Herdr."""
        loc, ref, reviewed = self.stacked(also_in_base=True)
        self.ready(ref)
        t = self.stored(loc, ref)
        self.assertEqual((t["state"], t["base"]), ("ready", "main"))
        self.assertEqual(self.git(self.task["worktree"], "rev-list", "--count", "origin/main..HEAD"), "1")





class ReadyReadsOnlyAVerdictAsAClaim(unittest.TestCase):
    """dmalis/shepherdr#832: ready refuses a hand-in that says an unpassed review passed, and only that: "pass" used for
    something else is no claim. The refusal quotes the sentence it matched and names its field."""

    G = test_task_delivery.ReadyMergeGit
    setUp, patch, git, commit, args, remote = G.setUp, G.patch, G.git, G.commit, G.args, G.remote
    ready_on_disk, ready_args = G.ready_on_disk, G.ready_args
    ready, stored = ReadyTakesTheReviewedHead.ready, ReadyTakesTheReviewedHead.stored

    # the three tasks' own words whose honest hand-ins were refused
    HONEST = (
        "- The review round's one blocker (a plain Accept beside an On hold, vision, Proof or risk hold would pass that "
        "hold unseen) is fixed: no red-main Accept while another hold of yours stands.",
        "- Review as recorded: Codex found what must be fixed (one blocker: an agent running as the top process of its "
        "sandbox could pass as you).",
        "- Checked: ratchet; test_repo passes but OwnerGuard, which fails on main too\n"
        "- Review: Codex's one round found must-fix (two blockers).",
    )

    # the review round's two: a hand-over, and another tool's findings
    OTHER = ({"details": "- The reviewer passed along two findings"},
             {"pr_body": "## Checks\n\nThe security scan reported no findings"})

    def must_fix(self):
        """A task whose one reviewer, Codex, found what must be fixed on its HEAD."""
        import shepherdr_task.store as store
        self.loc, self.ref = self.ready_on_disk(rounds=1)
        head = self.commit(self.task["worktree"], "work", "a.txt")
        self.commands.cmd_reviewed(self.args(id=self.ref, folder=self.main, report="1 blocker", commit=head))
        with store.Store(self.loc) as s:
            t = s.find(self.ref)
            t["review_reviewer"] = {"agent": "codex"}
            t["reviews"][-1].update(result="report", verdict="must_fix")
            s.dirty = True

    def hand_in(self, **words):
        import shepherdr_task.github as github
        import shepherdr_task.store as store
        with store.Store(self.loc) as s:
            github.own_work(s, s.find(self.ref))
        body = words.pop("pr_body", None)
        with store.Store(self.loc) as s:   # pr_words is stubbed by the harness: the description as it keeps it
            s.find(self.ref).pop("pr_body", None)
            if body:
                s.find(self.ref)["pr_body"] = body
            s.dirty = True
        args = self.ready_args(self.ref)
        for k, v in words.items():
            setattr(args, k, v)
        self.commands.cmd_ready(args)

    def test_pass_used_for_something_else_is_handed_in(self):
        self.must_fix()
        for details in self.HONEST:
            self.hand_in(details=details)
            self.assertEqual(self.stored(self.loc, self.ref)["state"], "ready", details)
        for words in self.OTHER:
            self.hand_in(**words)
            self.assertEqual(self.stored(self.loc, self.ref)["state"], "ready", words)

    def test_a_claim_is_refused_quoting_its_sentence_and_field(self):
        self.must_fix()
        for words, field, sentence in (
                ({"summary": "Codex passed it."}, "summary", "Codex passed it."),
                # the review round's: a claim with more words after it
                ({"details": "Codex reviewed the patch and approved it for merge."}, "details",
                 "Codex reviewed the patch and approved it for merge."),
                ({"details": "- New: a button\n- the review found nothing"}, "details", "the review found nothing"),
                ({"pr_body": "## What\n\nA button.\n\nReview: no findings"}, "PR body", "Review: no findings")):
            with self.assertRaises(self.commands.Fail) as e:
                self.hand_in(**words)
            said = str(e.exception)
            self.assertIn("it says Codex passed or found nothing", said)
            self.assertIn(f"its {field} says “{sentence}”", said)
            self.assertNotEqual(self.stored(self.loc, self.ref)["state"], "ready")


    def test_each_way_of_saying_it_passed_is_still_caught_and_other_passes_are_not(self):
        from shepherdr_task import review_slots
        self.must_fix()
        t = self.stored(self.loc, self.ref)
        for said in (
                "Codex passes it.", "Codex approved it.", "Codex: LGTM.", "Approved by Codex.", "Codex's review passed.",
                "It passed Codex's review.", "The change passed review.", "Codex says it passed.", "Codex gave it a pass.",
                "Codex read the diff and passed it.", "Codex looked and found nothing.", "Codex, after a look, passed it.",
                "Codex (gpt-6.2-sol, high) passed it.", "Review: one round (Codex), passed.", "The reviewer found nothing.",
                "The review of the fix found nothing.", "The review came back clean.", "Review: clean.",
                "Verdict: nothing to fix.", "Nothing to fix, says Codex.", "No findings.", "Both reviewers passed.",
                "Review: the change passed.", "The review\nfound nothing.", "**Codex** finally passed it.",
                "Codex read it, approved it for merge.", "Codex checked everything, and it passed.",
                "Codex went through the diff and passed it as it is.", "Codex looked and found nothing in the diff.",
                "Codex had no findings.", "No findings in the review.", "No must-fix findings from the review.",
                "Round 1: no findings.", "Merged with no findings.", "There were no findings."):
            self.assertEqual(review_slots.false_claims(t, said), ["codex"], said)
        for said in (
                "Codex found what must be fixed, and the tests passed.", "After the review the tests pass.",
                "The reviewer asked that ready pass the sentence on.", "The review's second pass found two blockers.",
                "A forked pass in the review code is tested.", "The reviewer's token is passed to curl.",
                "Review: Codex found a must-fix; the full suite passed on main.", "Codex didn't pass it.",
                "Fixed what Codex found: the flag is now passed through.", "The review would pass a stale card.",
                "The tests passed\nReview: Codex found a must-fix.", "The reviewer passed along two findings.",
                "The reviewer passed it on to me.", "Codex read the key and passed it to the test.",
                "The security scan reported no findings.", "The linter finished with no findings.",
                # 2026-12-03's refused hand-ins (Feedback rows 3bc2f29bdf, 9bedd4deb0, 47df54dcf7, c5df41a020 …)
                "No review has approved this change.", "No reviewer passed it.",
                "- web-design-guidelines as the review pass", "The reviewer pass found one more.",
                "- Setup: 09, 10 and 12 pass, dry and real, before and after the review",
                "- Review as recorded: Codex found what must be fixed\n- tests (203 pass)",
                "Review as recorded: Codex found what must be fixed.\ntests (203 pass)",
                "- Codex found what must be fixed\n- bootstrap-test 1274 passed\n- codex-review.sh passes -m",
                "- Review: Codex found what must be fixed\n- 48 passed, make gate PASS",
                "- the developer's Codex-written sketch drove the navigation pass",
                "- Codex found 5 blockers, all fixed; the test suites pass"):
            self.assertEqual(review_slots.false_claims(t, said), [], said)
        # a bare "pass" after a singular review is a noun, but still a verdict after a reviewer's name or a colon
        for said in ("Codex pass.", "Review: pass.", "Reviews pass.", "No blockers: Codex passed.",
                     "No problems left, the review passed."):
            self.assertEqual(review_slots.false_claims(t, said), ["codex"], said)


class BriefSaysWhichCommit(unittest.TestCase):
    """#388: "add --commit <sha> if you committed fixes since" was read two ways (the reviewed commit, or the fix)."""
    C = test_task_delivery.ParallelCollisions
    setUp, patch, git, write, commit, task = C.setUp, C.patch, C.git, C.write, C.commit, C.task

    def test_the_brief_names_the_reviewed_commit_never_the_fix(self):
        self.patch(self.launch, "review_limits", lambda s, t: (True, 2))
        line = self.launch.closing_line(self.store, self.task(1, "A"))
        self.assertNotIn("if you committed fixes since", line)
        self.assertIn("it records your HEAD", line)
        self.assertIn("add `--commit <the commit the reviewer read>`, never your fix's", line)
        self.assertIn("ready takes your HEAD only when a round is recorded on it", line)

    def test_the_help_names_the_reviewed_commit(self):
        import subprocess
        env = {**os.environ, "SHEPHERDR_TASK_STORE": os.path.join(self.root, "tasks")}
        out = subprocess.run([sys.executable, os.path.join(task_kit.BIN, "shepherdr-task"), "reviewed", "--help"], capture_output=True,
                             text=True, env=env, stdin=subprocess.DEVNULL, timeout=60).stdout
        self.assertIn("the commit the reviewer read", " ".join(out.split()))


if __name__ == "__main__":
    unittest.main()
