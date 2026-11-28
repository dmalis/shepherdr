"""dmalis/shepherdr "Reviewer catch-up wording" (#475, part of "Work never stalls unseen", #438): what a task's agent is
told about its review. The brief tells a worktree task to catch up with its base before its first review round, and what
ready does when the base moves again (today's rules: commands.review_refusal, carried_over); everywhere a worker waits
on its own reviewer it names `herdr-task wait-for`, never a bare `hc wait`; and every herdr-task command line these
texts name parses with herdr-task's real argument parser. A real throwaway git repo (ParallelCollisions'); hc and gh
never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import contextlib
import inspect
import io
import os
import re
import shlex
import sys
import unittest
from unittest import mock

import test_herdr_task as H

sys.path.insert(0, H.BIN)

PLACEHOLDER = re.compile(r'"<[^>]*>"|<[^>]*>')


class Parsed(BaseException):
    """The real parser took the line: stop before its command runs."""


def herdr_task_lines(text):
    """Every backticked command in text that runs herdr-task (by its full path or its bare name)."""
    out = []
    for span in re.findall(r"`([^`]+)`", text):
        first = span.split(" ", 1)[0]
        if os.path.basename(first) == "herdr-task":
            out.append(span)
    return out


def parse(line):
    """The line's argv as herdr-task's own parser (cli.main) reads it, or the parser's error. Placeholders such as
    `<its name>` stand for one word, "1" (a number where one is asked for, like --done)."""
    from herdr_task import cli
    argv = shlex.split(PLACEHOLDER.sub("1", line))[1:]
    real = argparse.ArgumentParser.parse_args

    def spy(self, args=None, namespace=None):
        raise Parsed(real(self, args, namespace))

    err = io.StringIO()
    old = sys.argv
    sys.argv = ["herdr-task", *argv]
    try:
        with mock.patch.object(argparse.ArgumentParser, "parse_args", spy), contextlib.redirect_stderr(err):
            cli.main()
    except Parsed as p:
        return p.args[0]
    except SystemExit:
        return err.getvalue().strip() or "refused"
    finally:
        sys.argv = old
    return "it ran without parsing"


class Words(unittest.TestCase):
    C = H.ParallelCollisions
    setUp, patch, git, write, commit, task = C.setUp, C.patch, C.git, C.write, C.commit, C.task

    def brief(self, t, on=True, rounds=2, argv=None):
        self.patch(self.launch, "review_limits", lambda s, task: (on, rounds))
        return self.launch.closing_line(self.store, t, argv=argv)

    def notices(self, name="shop-t5-review"):
        from herdr_task import reviewer_start
        k = {"name": name, "address": "t5", "labels": {"herdr.agent": "codex"}}
        return [reviewer_start.message(k, "startup", "Asks to trust this folder"), reviewer_start.message(k, "screen", "")]


class CatchUpBeforeReview(Words):
    def test_a_worktree_task_catches_up_before_its_first_round_and_hears_the_rules(self):
        line = self.brief(self.task(1, "A"), rounds=3)
        rebase = line.index("before ready, fetch and rebase your branch onto main's newest")
        review = line.index("Review is on:")
        catch = line.index("Catch up before you review, too: fetch and rebase onto main's newest (as above) before your "
                           "first review round")
        self.assertLess(rebase, review)
        self.assertLess(review, catch)
        for words in ("record the round on that commit",
                      "If main moves again before ready, catch up once more.",
                      # the review sentence's "a round recorded on it", and the carry-over as its exception
                      "ready takes your HEAD only when a round is recorded on it",
                      "Ready also takes a commit no round was recorded on when a reviewed commit's round carries over to "
                      "it: a clean merge of main onto a reviewed commit, or your own changes against main left exactly as "
                      "they were reviewed (a rebase, or a conflict resolution that kept them as they were), keeps the round.",
                      "Own changes that differ from the reviewed ones (a resolution that changed them, anything new) need "
                      "a new round while rounds are left",
                      "once all 3 are used, ready takes your final commit unreviewed: say so in ready's --details"):
            self.assertIn(words, line)
        self.assertNotIn("a conflict you resolved", line)  # a resolution keeping both sides keeps the round (#1178)

    def test_its_own_base_is_named(self):
        t = {**self.task(1, "A"), "base": "develop"}
        line = self.brief(t)
        self.assertIn("fetch and rebase onto develop's newest (as above) before your first review round", line)
        self.assertIn("a clean merge of develop onto a reviewed commit", line)

    def test_a_task_in_the_folder_itself_has_nothing_to_catch_up_but_waits_the_same_way(self):
        line = self.brief({**self.task(1, "A"), "mode": "here"})
        self.assertNotIn("Catch up before you review", line)
        self.assertIn(" wait-for <its name> --timeout 600`, not a bare `hc wait`", line)

    def test_review_off_says_neither(self):
        line = self.brief(self.task(1, "A"), on=False)
        self.assertNotIn("Catch up before you review", line)
        self.assertNotIn("wait-for <its name>", line)

    def test_the_rules_it_spells_out_are_the_ones_ready_applies(self):
        """Pins the seams the words describe: ready keeps a round over a clean base merge or the same own changes
        (#741, #1178), and takes the final commit once all rounds are used (#1557). The sync's gate reads the last
        round's exact head, unchanged by this slice."""
        from herdr_task import commands
        self.assertEqual(list(inspect.signature(commands.carried_over).parameters), ["s", "t", "wt", "reviewed", "head"])
        src = inspect.getsource(commands.carried_over)
        self.assertIn("base_merges_only(", src)
        self.assertIn("same_own_changes(", src)
        self.assertIn("if rounds_used(t) >= rounds:\n        return None", inspect.getsource(commands.review_refusal))
        with open(os.path.join(H.ROOT, "fork", "sync", "gate.py")) as f:
            gate = f.read()
        self.assertIn('return ((v.get("review_rounds") or {}).get("last") or {}).get("head")', gate)


class WaitFor(Words):
    def test_every_worker_wait_on_its_reviewer_names_wait_for(self):
        texts = [self.brief(self.task(1, "A")), self.brief(self.task(2, "B"), argv=["codex"]), *self.notices()]
        for text in texts:
            self.assertFalse(re.search(r"`hc wait [^`]", text), text)
        for notice in self.notices():
            self.assertIn(" wait-for shop-t5-review --timeout 600`", notice)
        self.assertIn("`hc run`/`herdr-task wait-for`/`hc read`/", texts[1])


class CommandLinesParse(Words):
    def refusal(self):
        """ready's refusal for a worktree task with no round on its HEAD (commands.review_refusal)."""
        from herdr_task import commands
        t = {**self.task(3, "C"), "review_gate": True, "reviews": [], "started": 0}
        t["head"] = self.git(t["worktree"], "rev-parse", "HEAD")
        self.patch(commands, "review_limits", lambda s, task: (True, 2))
        text = commands.review_refusal(self.store, t, t["worktree"])
        self.assertIn("isn't reviewed", text)
        return text

    def check(self, texts, verbs):
        lines = [ln for text in texts for ln in herdr_task_lines(text)]
        self.assertLessEqual(verbs, {shlex.split(PLACEHOLDER.sub("1", ln))[1] for ln in lines})
        for ln in lines:
            got = parse(ln)
            self.assertIsInstance(got, argparse.Namespace, f"{ln!r}: {got}")
            self.assertEqual(got.cmd, shlex.split(PLACEHOLDER.sub("1", ln))[1])

    def test_every_herdr_task_line_named_parses_with_the_real_parser(self):
        self.check([self.brief(self.task(1, "A")), self.brief({**self.task(2, "B"), "mode": "here"}), *self.notices(),
                    self.refusal()], {"ready", "reviewed", "status", "alert", "feedback", "wait-for"})

    def test_the_hc_lines_to_its_own_reviewer_are_ones_shepherdr_lets_it_run(self):
        """hc is herdr-core's CLI, not in CI and refused under test, so its own parser can't run here: each hc line the
        notices name to a worker's own reviewer is one launch.own_command lets a Codex worker run escalated without
        asking (its sandbox can't reach hc), and another terminal's name fails it."""
        lines = [ln for text in self.notices() for ln in re.findall(r"`(hc [^`]+)`", text)]
        self.assertEqual(sorted(ln.split()[1] for ln in lines), ["kill", "read"])
        for ln in lines:
            self.assertTrue(self.launch.own_command(self.launch.own_path(), ln, True), ln)
        self.assertFalse(self.launch.own_command(self.launch.own_path(), "hc read shepherdr-assistant", True))

    def test_a_line_the_parser_refuses_is_caught(self):
        self.assertNotIsInstance(parse("herdr-task wait-for <its name> --timeout soon"), argparse.Namespace)
        self.assertNotIsInstance(parse("herdr-task wait-for <its> <name>"), argparse.Namespace)


class SettingsBlockParses(unittest.TestCase):
    """The Settings block's Reviewer line, as a brief renders it (ReviewerLine's), names wait-for: it parses too."""
    setUp, line = H.ReviewerLine.setUp, H.ReviewerLine.line

    def test_its_wait_for_line_parses_with_the_real_parser(self):
        for codex in ("ready", "signed-out"):
            text = self.line(codex)["text"]
            lines = herdr_task_lines(text)
            self.assertEqual([shlex.split(PLACEHOLDER.sub("1", ln))[1] for ln in lines], ["wait-for"], text)
            got = parse(lines[0])
            self.assertIsInstance(got, argparse.Namespace, got)
            self.assertEqual((got.cmd, got.timeout), ("wait-for", 600))


if __name__ == "__main__":
    unittest.main()
