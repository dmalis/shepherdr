"""dmalis/shepherdr "Reviewer catch-up wording" (#475, part of "Work never stalls unseen", #438): what a task's agent is
told about its review. The brief tells a worktree task to catch up with its base before its first review round, and what
ready does when the base moves again (today's rules: commands.review_refusal, carried_over); everywhere a worker waits
on its own reviewer it names `shepherdr-task wait-for`, never a bare `hc wait`; and every shepherdr-task command line these
texts name parses with shepherdr-task's real argument parser. A real throwaway git repo (ParallelCollisions'); hc and gh
never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import contextlib
import inspect
import io
import os
import re
import shlex
import subprocess
import sys
import unittest
from unittest import mock

import task_kit  # noqa: E402
import test_task_delivery  # noqa: E402
import test_task_review_ledger  # noqa: E402
import test_task_schedules  # noqa: E402

sys.path.insert(0, task_kit.BIN)

PLACEHOLDER = re.compile(r'"<[^>]*>"|<[^>]*>')


class Parsed(BaseException):
    """The real parser took the line: stop before its command runs."""


def herdr_task_lines(text):
    """Every backticked command in text that runs shepherdr-task (by its full path or its bare name)."""
    out = []
    for span in re.findall(r"`([^`]+)`", text):
        first = span.split(" ", 1)[0]
        if os.path.basename(first) == "shepherdr-task":
            out.append(span)
    return out


def parse(line):
    """The line's argv as shepherdr-task's own parser (cli.main) reads it, or the parser's error. Placeholders such as
    `<its name>` stand for one word, "1" (a number where one is asked for, like --done)."""
    from shepherdr_task import cli
    argv = shlex.split(PLACEHOLDER.sub("1", line))[1:]
    real = argparse.ArgumentParser.parse_args

    def spy(self, args=None, namespace=None):
        raise Parsed(real(self, args, namespace))

    err = io.StringIO()
    old = sys.argv
    sys.argv = ["shepherdr-task", *argv]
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
    C = test_task_delivery.ParallelCollisions
    setUp, patch, git, write, commit, task = C.setUp, C.patch, C.git, C.write, C.commit, C.task

    def brief(self, t, on=True, rounds=2, argv=None):
        self.patch(self.launch, "review_limits", lambda s, task: (on, rounds))
        return self.launch.closing_line(self.store, t, argv=argv)

    def notices(self, name="shop-t5-review"):
        from shepherdr_task import reviewer_start
        k = {"name": name, "address": "t5", "labels": {"shepherdr.agent": "codex"}}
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

    def test_a_task_in_the_folder_itself_hears_its_folder_is_read_only_where_the_wall_is_required(self):
        """#1175: where the execution boundary is required, a --here task starts with its folder read-only
        (launch.here_paths), and its brief says so first; a worktree task, or the wall off, hears nothing of it."""
        t = self.task(1, "A")
        here = {**t, "mode": "here"}
        said = "this task's folder and its repo's git folder are read-only inside it, so change no files there"
        self.patch(self.launch, "wall_policy", lambda: ({}, "", False))
        self.assertNotIn(said, self.brief(here))
        self.patch(self.launch, "wall_policy", lambda: ({}, "", True))
        self.assertIn(said, self.brief(here))
        self.assertIn("put your result in an artifact", self.brief(here))
        self.assertNotIn(said, self.brief(t))

    def test_its_own_base_is_named(self):
        t = {**self.task(1, "A"), "base": "develop"}
        line = self.brief(t)
        self.assertIn("fetch and rebase onto develop's newest (as above) before your first review round", line)
        self.assertIn("a clean merge of develop onto a reviewed commit", line)

    def test_a_task_in_the_folder_itself_has_nothing_to_catch_up_but_waits_the_same_way(self):
        line = self.brief({**self.task(1, "A"), "mode": "here"})
        self.assertNotIn("Catch up before you review", line)
        self.assertIn("` in the foreground, again on each exit 3", line)  # #562: it fits a CLI's 2-minute command limit
        self.assertIn(" wait-for <its name> --timeout 540` in the foreground, again on each exit 3 until it says done (give that command a 10-minute time limit: Bash `timeout` 600000), not a bare `hc wait`", line)

    def test_review_off_says_neither(self):
        line = self.brief(self.task(1, "A"), on=False)
        self.assertNotIn("Catch up before you review", line)
        self.assertNotIn("wait-for <its name>", line)

    def test_the_rules_it_spells_out_are_the_ones_ready_applies(self):
        """Pins the seams the words describe: ready keeps a round over a clean base merge or the same own changes
        (#741, #1178), and takes the final commit once all rounds are used (#1557). The sync's gate reads the last
        round's exact head, unchanged by this slice."""
        from cmdspace import commands
        self.assertEqual(list(inspect.signature(commands.carried_over).parameters), ["s", "t", "wt", "reviewed", "head"])
        src = inspect.getsource(commands.carried_over)
        self.assertIn("base_merges_only(", src)
        self.assertIn("same_own_changes(", src)
        self.assertIn("if rounds_used(t) >= rounds:\n        return None", inspect.getsource(commands.review_refusal))
        with open(os.path.join(task_kit.ROOT, "tools", "sync", "gate.py")) as f:
            gate = f.read()
        # the last round, whole (its exact head, and its words for the must-fix gate: #734's review)
        self.assertIn('return (v.get("review_rounds") or {}).get("last") or {}', gate)
        self.assertIn('last = round_.get("head")\n    if last != head:', gate)


class WaitFor(Words):
    def test_every_worker_wait_on_its_reviewer_names_wait_for(self):
        texts = [self.brief(self.task(1, "A")), self.brief(self.task(2, "B"), argv=["codex"]), *self.notices()]
        for text in texts:
            self.assertFalse(re.search(r"`hc wait [^`]", text), text)
        for notice in self.notices():
            self.assertIn(" wait-for shop-t5-review --timeout 540`", notice)
        self.assertIn("`hc run`/`shepherdr-task wait-for`/`hc read`/", texts[1])


class CommandLinesParse(Words):
    def refusal(self):
        """ready's refusal for a worktree task with no round on its HEAD (commands.review_refusal)."""
        from cmdspace import commands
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
                    self.refusal()], {"ready", "reviewed", "status", "alert", "feedback", "wait-for", "ask"})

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
        self.assertNotIsInstance(parse("shepherdr-task wait-for <its name> --timeout soon"), argparse.Namespace)
        self.assertNotIsInstance(parse("shepherdr-task wait-for <its> <name>"), argparse.Namespace)


class SettingsBlockParses(unittest.TestCase):
    """The Settings block's Reviewer line, as a brief renders it (ReviewerLine's), names wait-for: it parses too."""
    setUp, line = test_task_review_ledger.ReviewerLine.setUp, test_task_review_ledger.ReviewerLine.line

    def test_its_wait_for_line_parses_with_the_real_parser(self):
        for codex in ("ready", "signed-out"):
            text = self.line(codex)["text"]
            lines = herdr_task_lines(text)
            self.assertEqual([shlex.split(PLACEHOLDER.sub("1", ln))[1] for ln in lines], ["wait-for"], text)
            got = parse(lines[0])
            self.assertIsInstance(got, argparse.Namespace, got)
            self.assertEqual((got.cmd, got.timeout), ("wait-for", 540))


class BriefCheck(unittest.TestCase):
    """dmalis/shepherdr "Briefs that work as written" (#306, #380, #441, #442; part of #438, L7): brief_check reads the
    shepherdr-task lines a brief names with shepherdr-task's own parser. A hand-in its task can't do is refused; a command or
    flag this shepherdr-task doesn't have is a heads-up (a brief for Shepherdr's own work may name one it builds)."""

    def setUp(self):
        from shepherdr_task import brief_check
        self.b = brief_check

    def test_told_and_nothing_only_in_a_schedules_brief(self):
        # #306: a release task no schedule starts was told to end with ready --told (the real brief's words)
        brief = 'Done: `shepherdr-task ready --told "<live sha, tag, catalog version, KNOWN list, reds on the board now>"`.'
        refused, heads = self.b.check(brief, worktree=True)
        self.assertEqual(len(refused), 1, refused)
        self.assertIn("only for a schedule's run", refused[0])
        self.assertEqual(self.b.check(brief, schedule=True, worktree=True), ([], []))
        self.assertTrue(self.b.check("End with `/x/shepherdr-task ready SD-1 --folder /f --nothing`.", own=("SD-1",))[0])

    def test_a_worktree_task_never_opens_its_own_pull_request_by_hand(self):
        # #441: "add --pr <n> if you changed code", then "open the pull request yourself with gh pr create"
        for brief in ("Then `shepherdr-task ready --summary \"<s>\" --pr <n>` if you changed code.",
                      "If it had to, push your branch, open the pull request yourself with `gh pr create`, and add --pr."):
            refused, _ = self.b.check(brief, worktree=True)
            self.assertEqual(len(refused), 1, brief)
            self.assertIn("opens its pull request itself", refused[0])
            self.assertEqual(self.b.check(brief, worktree=True, taken_pr=True)[0], [])  # a task that took one
            self.assertEqual(self.b.check(brief)[0], [])  # in the folder itself ready opens none

    def test_a_command_or_flag_it_lacks_is_a_heads_up_and_a_shorthand_parses(self):
        refused, heads = self.b.check("Run `shepherdr-task status <task> \"x\" --pct 5`, then `shepherdr-task practice <task>`.")
        self.assertEqual(refused, [])
        self.assertEqual(len(heads), 2, heads)
        self.assertIn("unrecognized arguments: --pct", heads[0])
        self.assertIn("invalid choice: 'practice'", heads[1])
        # what is a brief's shorthand, a mention, a cut or quoted line, or optional parts: nothing
        for ok in ('`shepherdr-task ready --summary "<what changed>"`', "`shepherdr-task status`", "`shepherdr-task alert --task`",
                   "`shepherdr-task auto edit`", '`shepherdr-task tell-assistant vm/sp1 "…"`', "`shepherdr-task --on vm show …`",
                   '`shepherdr-task alert "<ask>" --task <t> --wait <id> [--choice "…"]`', "```\nshepherdr-task list --all   # all\n```"):
            self.assertEqual(self.b.check(ok), ([], []), ok)

    def test_another_tasks_ready_is_its_own(self):
        line = '`shepherdr-task ready OPS-17 --told "No changes"`'
        self.assertEqual(self.b.check("Finish the run: " + line, own=("SHEP-3",)), ([], []))
        self.assertTrue(self.b.check("Finish: " + line, own=("ops-17",))[0])
        self.assertTrue(self.b.check('`shepherdr-task ready <task> --told "x"`', own=("SHEP-3",))[0])  # a placeholder: its own

    def test_read_as_the_shell_reads_it(self):
        # a # or … inside quotes is the message's; a tab is a space; --version is answered before the parser
        for brief in ('`shepherdr-task ready SHEP-1 --told "See #14"`', '`shepherdr-task\tready --nothing`',
                      '`shepherdr-task ready --told "done … see the log"`', "`shepherdr-task ready … --nothing`",
                      "```\nshepherdr-task ready --nothing   # the end\n```"):
            self.assertEqual(len(self.b.check(brief, own=("SHEP-1",))[0]), 1, brief)
        self.assertEqual(self.b.check("`shepherdr-task --version`"), ([], []))
        self.assertEqual(self.b.check("`shepherdr-task`"), ([], []))
        self.assertEqual(self.b.check('`shepherdr-task ready --told "unclosed`'), ([], []))  # not a command as written

    def test_gh_pr_create_only_where_it_runs(self):
        for prose in ("Run `git status`, then document when gh pr create is appropriate, then `git log`.",
                      '`printf "gh pr create"`', "Never gh pr create."):
            self.assertEqual(self.b.check(prose, worktree=True), ([], []), prose)
        for runs in ("`git push -u origin HEAD && gh pr create --fill`", "```\ngit push\ngh  pr create\n```",
                     "`gh pr create`"):
            self.assertEqual(len(self.b.check(runs, worktree=True)[0]), 1, runs)

    def test_the_refusal_names_every_line_and_the_way_out(self):
        with self.assertRaises(self.b.Fail) as e:
            self.b.refuse("`shepherdr-task ready --told x` and `gh pr create`", "This brief", worktree=True)
        said = str(e.exception)
        self.assertIn("nothing was changed", said)
        self.assertEqual(said.count("\n- "), 2)
        self.assertIn("write it without backticks", said)
        self.assertEqual(self.b.refuse("No commands here.", "This brief"), "")

    def test_it_only_parses(self):
        """A line is never run: parse_args is the only call, and a line with --help prints nothing."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.b.check("`shepherdr-task ready --help`"), ([], []))
        self.assertEqual(out.getvalue(), "")
        # cli.main stays upstream's (other patches pin its inline parser): a spy stops it at parse_args, and what main
        # answers before its parser (another machine, a job, a held note) is never passed to it
        from unittest import mock
        from shepherdr_task import cli, link
        self.assertIn("p.parse_args(argv)", inspect.getsource(cli.main))
        with mock.patch.object(cli, "remote", lambda *a: self.fail("sent to another machine")), \
                mock.patch.object(link, "local_action", lambda *a: self.fail("ran a job")), \
                mock.patch("shepherdr_task.news.hold", lambda *a: self.fail("held a note")):
            for argv in (["--on", "vm", "ready", "1", "--nothing"], ["--detach", "accept", "1"], ["_hold", "t1"],
                         ["_job", "x"], ["--version"]):
                self.assertEqual(self.b.parsed(argv), (None, ""), argv)
        with mock.patch.object(cli, "dispatch", lambda *a: self.fail("ran"), create=True):
            ns, said = self.b.parsed(["ready", "SHEP-1", "--nothing"])
        self.assertEqual((ns.cmd, ns.nothing, said), ("ready", True, None))


class BriefCheckedAtAdd(unittest.TestCase):
    """add, edit and a schedule's add and edit refuse a brief whose hand-in its task can't do, before anything is kept.
    A real task list on disk and a throwaway git repo (Schedules32's)."""
    S = test_task_schedules.Schedules32
    setUp, run_cmd, add, auto, task = S.setUp, S.run_cmd, S.add, S.auto, S.task

    def tasks(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return list(s.data["tasks"]), list(s.data.get("automations") or [])

    def test_add_refuses_ready_told_in_a_task_no_schedule_starts_and_keeps_nothing(self):
        with self.assertRaises(self.Fail) as e:
            self.add("Release it", prompt='Step 6: `shepherdr-task ready --told "<live sha>"`.')
        self.assertIn("only for a schedule's run", str(e.exception))
        self.assertEqual(self.tasks(), ([], []))
        v = self.add("Release it", prompt="Step 6: say ready with the release facts.")
        self.assertNotIn("brief_heads_up", v)

    def test_add_refuses_gh_pr_create_in_a_worktree_task(self):
        with self.assertRaises(self.Fail):
            self.add("Fix it", here=False, worktree=True, prompt="Then open it with `gh pr create`.")
        self.assertEqual(self.tasks()[0], [])
        self.assertEqual(self.add("Fix it", prompt="Then open it with `gh pr create`.")["mode"], "here")

    def test_add_gives_a_heads_up_for_a_flag_it_lacks(self):
        v = self.add("Check", prompt='Say `shepherdr-task status <task> "x" --pct 5` often.')
        self.assertIn("--pct", v["brief_heads_up"])
        self.assertEqual(len(self.tasks()[0]), 1)

    def test_edit_refuses_a_new_brief_and_keeps_the_old(self):
        self.add("Release it", prompt="Go.")
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_edit, id="1", prompt="End with `shepherdr-task ready --nothing`.", title=None,
                         base=None, after=None, at=None, in_=None, branch=None, pr=None, move_to=None)
        self.assertEqual(self.task(1)["prompt"], "Go.")

    def test_edit_refuses_before_it_moves_or_restacks(self):
        self.add("Release it", prompt="Go.")
        with self.mock.patch.object(self.commands, "move_task", lambda args: self.fail("moved")), \
                self.mock.patch.object(self.commands, "set_base", lambda *a, **k: self.fail("restacked")):
            with self.assertRaises(self.Fail) as e:
                self.run_cmd(self.commands.cmd_edit, id="1", prompt="End with `shepherdr-task ready --nothing`.", title=None,
                             base="develop", after=None, at=None, in_=None, branch=None, pr=None, move_to="/elsewhere")
        self.assertIn("nothing was changed", str(e.exception))
        self.assertEqual(self.task(1)["prompt"], "Go.")

    def test_its_own_key_counts_and_another_tasks_does_not(self):
        v = self.add("Check", prompt='Then end the schedule run with `shepherdr-task ready APP-9 --told "<brief>"`.')
        self.assertNotIn("brief_heads_up", v)
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_edit, id="1", prompt='End `shepherdr-task ready APP-1 --told "x"`.', title=None,
                         base=None, after=None, at=None, in_=None, branch=None, pr=None, move_to=None)

    def test_a_schedules_brief_may_say_told_but_its_runs_never_open_a_pr_by_hand(self):
        self.auto("add", title="Morning", prompt='End with `shepherdr-task ready --told "<brief>"`.', when="weekdays 8:00",
                  space="sp1")
        with self.assertRaises(self.Fail):
            self.auto("add", title="Sweep", prompt="Fix and `gh pr create`.", when="hourly", space="sp1", here=False,
                      worktree=True)
        with self.assertRaises(self.Fail):
            self.auto("edit", id="1", prompt="Fix and `gh pr create`.", here=False, worktree=True)
        self.assertEqual([a["title"] for a in self.tasks()[1]], ["Morning"])
        self.assertEqual(self.tasks()[1][0]["mode"], "here")
        # a run's own brief ends with Shepherdr's words, which name --told: never what is checked
        self.auto("run-now", id="1")
        from shepherdr_task.brief_check import RUN_RULES_START
        self.assertIn(RUN_RULES_START, self.task(1)["prompt"])

    def test_a_run_that_changed_things_is_told_the_whole_command_and_where_its_words_go(self):
        # #380: a scheduled run told to end with --told had to commit docs too
        self.auto("add", title="Sweep", prompt="Go.", when="hourly", space="sp1")
        self.auto("run-now", id="1")
        rules = self.task(1)["prompt"]
        self.assertIn("--nothing and --told are refused: hand it in like any task, with the ready command at the end of "
                      "this brief, its --summary and, for what you would have told, --details", rules)
        head = subprocess.run(["git", "-C", self.folder, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["folder_start"] = head
            s.dirty = True
        subprocess.run(["git", "-C", self.folder, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
                          "--allow-empty", "-m", "docs"], check=True)
        with self.assertRaises(self.Fail) as e:
            test_task_schedules.Schedules32.ready(self, id="1", told="Found two things.")
        said = str(e.exception)
        self.assertRegex(said, r"`\S*shepherdr-task\S* ready APP-1 --folder \S+ --summary \"<what the person now sees or can do>\"`")
        self.assertIn("what you would have told in --details", said)
        line = re.search(r"`([^`]+)`", said).group(1)
        self.assertIsInstance(parse(line), argparse.Namespace)


class WhoOpensThePullRequest(Words):
    """#441: a worktree task's brief says ready pushes its branch and opens its pull request itself."""

    def test_said_once_for_a_worktree_task_only(self):
        line = self.brief(self.task(1, "A"), on=False)
        self.assertEqual(line.count("ready pushes your branch and opens its pull request itself: never `gh pr create` it "
                                    "yourself."), 1)
        self.assertNotIn("opens its pull request itself", self.brief({**self.task(2, "B"), "mode": "here"}, on=False))


class ResearchRound(Words):
    """#423, #464: a task with no commit of its own (a research task in the folder itself) records its review round on
    the artifact its reviewer read, never on the folder's commit. A real throwaway repo; the artifact list is faked."""

    def setUp(self):
        Words.setUp(self)
        from shepherdr_task import proof
        from cmdspace import commands
        self.commands = commands
        self.arts = [{"id": "report-1a2b", "title": "Which search index to use", "version": 3, "task": "SHEP-9", "at": 5,
                      "files": ["index.html"]}]
        self.patch(proof, "artifacts_of", lambda folder: self.arts)
        self.patch(proof, "artifact_anywhere", lambda ref: None)
        self.patch(commands, "review_limits", lambda s, t: (True, 1))
        self.said = []
        self.patch(commands, "say", lambda args, v, text=None: self.said.append(text))
        self.patch(commands, "view", lambda s, t, live=None, helpers=(): dict(t))
        self.patch(commands, "own_core_check", lambda: None)
        self.t = {"id": 9, "title": "Which search index to use", "state": "running", "mode": "here", "agents": [],
                  "review_gate": True, "started": 1, "folder_start": self.start,
                  "folder_branch": self.git(self.main, "rev-parse", "--abbrev-ref", "HEAD")}
        self.store.data["tasks"].append(self.t)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.main)

    def reviewed(self, **kw):
        self.commands.cmd_reviewed(argparse.Namespace(**{"id": "SHEP-9", "json": False, "folder": None, "report": "clean",
                                                         "commit": None, "proof": None, **kw}))
        return self.t["reviews"][-1]

    def test_recorded_on_the_artifact_never_on_mains_commit(self):
        r = self.reviewed(proof="report-1a2b")
        self.assertIsNone(r["head"])
        self.assertEqual(r["artifact"], {"id": "report-1a2b", "title": "Which search index to use", "version": 3})
        self.assertIn("review round 1 of 1 recorded for its artifact Which search index to use (report-1a2b, v3).", self.said[-1])
        self.assertNotIn(self.start[:7], self.said[-1])
        self.assertIsNone(self.commands.review_refusal(self.store, self.t, None))  # ready asks nothing more of it

    def test_without_proof_it_takes_the_artifact_it_published(self):
        self.assertEqual(self.reviewed()["artifact"]["id"], "report-1a2b")
        self.t["reviews"] = []
        self.arts.clear()
        r = self.reviewed()
        self.assertEqual((r["head"], r.get("artifact")), (None, None))
        self.assertIn("it has no commit of its own and no artifact yet", self.said[-1])

    def test_an_artifact_round_never_clears_or_spends_the_code_rounds(self):
        r = self.reviewed(proof="report-1a2b")
        self.assertTrue(r["no_commit"])
        self.assertEqual(self.commands.rounds_used(self.t), 0)
        self.assertEqual(self.commands.rounds_this_run(self.t), [])
        # code committed after it: ready still asks for a round of that code, and one is left to record
        self.write(self.main, "app.py", "x = 1\n")
        mine = self.commit(self.main, "code after all")
        self.assertIn("isn't reviewed", self.commands.review_refusal(self.store, self.t, None))
        self.assertEqual(self.reviewed()["head"], mine)
        self.assertIsNone(self.commands.review_refusal(self.store, self.t, None))

    def test_a_new_file_in_its_own_worktree_is_work_of_its_own(self):
        wt = os.path.join(self.root, "wt7")
        self.git(self.main, "worktree", "add", "-q", "-b", "task/7", wt, self.start)
        self.t.update(mode="worktree", worktree=wt, branch="task/7", base="main", start=self.start)
        self.write(wt, "new.py", "x = 1\n")  # untracked
        with self.assertRaises(self.commands.Fail) as e:
            self.reviewed(proof="report-1a2b")
        self.assertIn("has changes of its own", str(e.exception))
        os.remove(os.path.join(wt, "new.py"))
        self.assertEqual(self.reviewed(proof="report-1a2b")["artifact"]["id"], "report-1a2b")

    def test_an_unknown_artifact_is_refused(self):
        with self.assertRaises(self.commands.Fail):
            self.reviewed(proof="nope")
        self.assertNotIn("reviews", self.t)

    def test_a_task_with_commits_of_its_own_is_reviewed_by_its_commit(self):
        self.write(self.main, "notes.md", "x\n")
        mine = self.commit(self.main, "its own")
        with self.assertRaises(self.commands.Fail) as e:
            self.reviewed(proof="report-1a2b")
        self.assertIn("its review is of its commit", str(e.exception))
        self.assertEqual(self.reviewed()["head"], mine)

    def test_the_brief_says_how_and_its_line_parses(self):
        line = self.brief(self.t)
        self.assertIn("No commit of your own (a research task, its work an artifact): give your reviewer the artifact's "
                      "files at its newest version (`shepherdr-artifact show <its id>` says where they are) in place of a diff", line)
        got = [ln for ln in herdr_task_lines(line) if " --proof " in ln]
        self.assertEqual(len(got), 1)
        ns = parse(got[0])
        self.assertEqual((ns.cmd, ns.proof), ("reviewed", "1"))
        self.assertNotIn("No commit of your own", self.brief(self.task(1, "A")))  # a worktree task's review is its commit


class OneRepliesRule(unittest.TestCase):
    """#440, #499: every place that tells an agent about suggested replies gives one rule, reply_note.WHEN: only when
    they save the person a step (a question, options or a clear next action), never on a reply that only reports, never
    a bare acknowledgement, and never a hand-in, a no-reply or a question with its own cards. It once said "end each
    reply" and "always at least one", which put "Sounds good" bubbles under every status update."""

    OLD = ("end each reply", "Always at least one")

    def places(self):
        """Each place's words: the shipped templates, the built-in worker words, the session note, the Settings line."""
        from shepherdr_task import reply_note, templates
        out = {"WORKER_MD": templates.WORKER_MD, "FORM": reply_note.FORM, "SETTINGS_ON": reply_note.SETTINGS_ON}
        for name in ("worker.md", "assistant.md"):
            with open(os.path.join(task_kit.ROOT, "templates", name)) as f:
                out[name] = next(ln for ln in f if ln.startswith("- Suggested replies"))
        return out

    def test_every_place_says_the_same_rule(self):
        from shepherdr_task.reply_note import WHEN
        self.assertIn("only when they save the person a step", WHEN)
        self.assertIn("never on a reply that only reports", WHEN)
        for bare in ('"Sounds good"', '"Ok"', '"Thanks"'):
            self.assertIn(bare, WHEN)
        for name, words in self.places().items():
            self.assertIn(WHEN, words, name)
            for old in self.OLD:
                self.assertNotIn(old, words, name)

    def test_the_settings_lines_are_one(self):
        """The brief's Settings line (settings.py) and the Assistant's (assistant_settings.py) are the same words."""
        from shepherdr_task import assistant_settings, reply_note, settings
        for mod in (settings, assistant_settings):
            with open(mod.__file__) as f:
                src = f.read()
            self.assertIn("SETTINGS_ON", src, mod.__name__)
            self.assertNotIn("one to three replies the person would likely send next", src, mod.__name__)
        self.assertTrue(reply_note.SETTINGS_ON.startswith("on (end a reply with one to three replies"))

    def test_the_hand_in_and_no_reply_get_none(self):
        from shepherdr_task.reply_note import FORM, HANDIN
        self.assertIn("None in a hand-in (as above), in a no-reply, or when a question already has its own cards.", FORM)
        self.assertIn("no suggested replies", HANDIN)
        for name in ("worker.md", "assistant.md"):
            self.assertIn("None in a no-reply, or when you ask a multiple-choice question that already has its own "
                          "cards.", self.places()[name])

    def test_an_old_worker_template_gets_the_rule(self):
        """An unedited old built-in gets today's; one the person edited, still saying the old words, gets the new ones
        and keeps the person's own."""
        import tempfile
        from shepherdr_task import templates
        self.assertIn(templates.WORKER_MD_BEFORE_WHEN, templates.OLD_WORKERS)
        with open(os.path.join(task_kit.ROOT, "templates", "worker.md")) as f:
            shipped = templates.FRONT.sub("", f.read())
        old_shipped = shipped
        for old, new in templates.WHEN_PAIRS:
            old_shipped = old_shipped.replace(new, old)
        self.assertNotEqual(old_shipped, shipped)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(templates, "TEMPLATES", d):
            for body, want in ((templates.WORKER_MD_BEFORE_WHEN, templates.WORKER_MD),
                               ("My own words.\n" + old_shipped, "My own words.\n" + shipped)):
                with open(os.path.join(d, "worker.md"), "w") as f:
                    f.write(templates.TEMPLATE_HEADS["worker"] + body)
                self.assertEqual(templates.instructions("worker"), want.strip())
                with open(os.path.join(d, "worker.md")) as f:
                    self.assertNotIn("Always at least one", f.read())  # written back: hc templates shows the same


class PlannedDescriptionToTheReviewer(unittest.TestCase):
    """dmalis/shepherdr#548: the worker template says to give the reviewer the planned pull request description
    (reviewed --pr-body), once, in the review rule; an older template, unedited or edited, gets it."""

    def test_the_shipped_built_in_and_older_templates_say_it(self):
        import tempfile
        from shepherdr_task import templates
        with open(os.path.join(task_kit.ROOT, "templates", "worker.md")) as f:
            shipped = templates.FRONT.sub("", f.read())
        for words in (shipped, templates.WORKER_MD):
            self.assertEqual(words.count(templates.PR_BODY_RULE), 1)
            self.assertIn('shepherdr-task reviewed --pr-body "<it>"', words)
        old = shipped.replace(templates.PR_BODY_RULE + " ", "")
        self.assertNotIn("--pr-body \"<it>\"", old)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(templates, "TEMPLATES", d):
            for body, want in ((old, shipped), ("My own words.\n" + old, "My own words.\n" + shipped),
                               (templates.WORKER_MD_BEFORE_WHEN, templates.WORKER_MD)):
                with open(os.path.join(d, "worker.md"), "w") as f:
                    f.write(templates.TEMPLATE_HEADS["worker"] + body)
                self.assertEqual(templates.instructions("worker"), want.strip())
                self.assertEqual(templates.instructions("worker"), want.strip(), "once, the second read too")


class AssistantNote(unittest.TestCase):
    """#275, #442: the Assistant's session note says how a brief works as written (our words, from our own file: the
    templates stay upstream's), after its settings, before the Reactions words (upstream's tests read them last)."""

    def test_its_new_session_is_told(self):
        from unittest import mock
        from shepherdr_task import assistant_settings as a, brief_check
        rs = [{"key": "reactions", "value": "off", "label": "Reactions", "text": "off", "by": None}]
        with mock.patch.object(a, "hc_json", lambda *x: {"labels": {}}), mock.patch.object(a, "is_coordinator", lambda k: True), \
                mock.patch.object(a, "rows", lambda *x: rs), mock.patch.object(a, "space_of", lambda k: None), \
                mock.patch.object(a, "run", lambda *x: None):
            note = a.session_note("t1")
        self.assertTrue(note.endswith("\n" + brief_check.ASSISTANT_NOTE + "\n" + a.reactions.OFF))
        for words in ("bq has no --account", "add refuses those", "a dry run that needs sudo under \"no sudo\"",
                      "never ready --told or --nothing outside a schedule, ready --pr or gh pr create"):
            self.assertIn(words, brief_check.ASSISTANT_NOTE)


class TemplatesParse(unittest.TestCase):
    """Every shepherdr-task line written out in full in the Assistant's and the worker's templates parses with the real
    parser: brief_check finds nothing there (a bare mention, "`shepherdr-task status`", is no command)."""

    def test_no_line_is_refused_or_unknown(self):
        from shepherdr_task import brief_check
        for name in ("assistant.md", "worker.md"):
            with open(os.path.join(task_kit.ROOT, "templates", name)) as f:
                text = f.read()
            self.assertGreater(len(brief_check.command_lines(text)), 5, name)
            self.assertEqual(brief_check.check(text, schedule=True), ([], []), name)


if __name__ == "__main__":
    unittest.main()
