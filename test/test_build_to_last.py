"""Build to last (dmalis/shepherdr#794): tasks.build_to_last, an advice setting, on by default. On, the worker's brief,
the reviewer's prompt Herdr writes and the Assistant's settings note each carry their words; off, none of them does.
Everywhere's, a repo's over it. The words are pinned here as #794 wrote them, never read back from the code."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import assistant_settings, build_to_last, switch_offer  # noqa: E402
import shepherdr_task.settings as settings_mod  # noqa: E402
import test_shepherdr_task  # noqa: E402  (its classes reused below, never imported by name: they would run here too)
import test_review_records  # noqa: E402
import test_project_vision  # noqa: E402

# #794's words, as the issue gives them
WORKER = ("Build for the next change, not only this one. Before you write, find the code that already owns this and change "
          "it there, never a second way beside it. Use the project's own words for its things (its docs, its screens, the "
          "names already in the code) in code, tests and messages. Put new behaviour behind a small interface and test it "
          "through that interface, with expected values that don't come from the code under test. Follow the project's own "
          "written rules and recorded decisions where it keeps any. What should change but is outside your task goes in "
          "your ready details as a follow-up, never into this change. Where your CLI has a skill that fits a step, use it.")
REVIEWER = ("Also read the change as whoever changes this area next: a second way to do what the project already does in "
            "one place, a new name for a thing the project already names, a test that only repeats the code or reaches past "
            "the interface, a rule in the project's own instruction files it breaks. Each is a finding like any other, with "
            "file, line and level. One that only makes the next change harder is minor, unless the project's own files say "
            "it is more: it goes under \"Follow-up:\", first in that list.")
SPLIT = ("Each task is one behaviour through every layer it needs, small enough that one agent can hold all of it; an ask "
         "too big for that starts with a task that writes the plan, and the building tasks come after it.")
PROMPT = ("Each gets a short title for the person and a full prompt: the goal, the files in scope, the code that owns this "
          "today and the interface to keep or change, the project's words for the things involved, what is left out, what "
          "done looks like, how to check it, and \"don't merge or start other agents\". Read the code for these yourself: "
          "the person is asked only for decisions, never for facts the project can tell you.")
KEEP = ("A ready task's follow-ups about the code's shape (a second way to do one thing, a wrong name, a test that proves "
        "little) are kept, not dropped. When two tasks leave one in the same area, add one small cleanup task for that area "
        "with both in its brief and don't start it: it waits under Up next. Say so in one line. Never ask about it.")
# P5 and P6 condensed for the Assistant's session note, as its Assistant decided on review (the note shares Claude
# Code's 10,000-character hook cap with the project's vision), naming the command with the full text
CONDENSED = ("briefs name the code that owns the area, its interface and the project's words, read from the code (ask the "
             "person only decisions); one behaviour per task, a plan task first if too big. Keep a ready task's shape "
             "follow-ups; two in one area: one cleanup task, unstarted.")
ROW = f"- Build to last: on (advice): {CONDENSED} Full text: `shepherdr-task build-to-last --folder <repo>`"
# a phrase of each that names no skill and isn't in upstream's templates
MARKS = ("Build for the next change", "read the change as whoever changes this area next",
         "one behaviour through every layer it needs", "follow-ups about the code's shape",
         "briefs name the code that owns the area")


class TheBrief(unittest.TestCase):
    """The worker's brief: its Settings block's Build to last line (`show` prints the same block)."""
    _f = test_shepherdr_task.TaskFlow
    setUp, patch, git, commit, settings = _f.setUp, _f.patch, _f.git, _f.commit, _f.settings

    def block(self, d, sources=True):
        self.settings(d)
        return settings_mod.settings_block(self.store, self.task, sources=sources)

    def line(self, d):
        block = self.block(d)
        got = [x for x in block.split("\n") if x.startswith("- Build to last: ")]
        self.assertEqual(len(got), 1, block)
        return got[0]

    def test_on_by_default_the_brief_carries_the_workers_words(self):
        self.assertIs(settings_mod.DEFAULTS["tasks"]["build_to_last"], True)
        self.settings({})
        self.assertIs(settings_mod.settings_for(self.store)["tasks"]["build_to_last"], True)
        self.assertEqual(settings_mod.setting_sources(self.store)["tasks.build_to_last"], "default")
        self.assertEqual(self.line({}), f"- Build to last: {WORKER} (Herdr's default)")
        self.assertIn(f"- Build to last: {WORKER}\n", self.block({}, sources=False) + "\n")

    def test_off_the_brief_says_off_and_none_of_the_words(self):
        line = self.line({"everywhere": {"tasks": {"build_to_last": False}}})
        self.assertEqual(line, "- Build to last: off (your setting everywhere)")
        block = self.block({"everywhere": {"tasks": {"build_to_last": False}}})
        for mark in MARKS:
            self.assertNotIn(mark, block)

    def test_a_repos_own_value_wins_over_everywhere_and_shows_its_source(self):
        d = {"everywhere": {"tasks": {"build_to_last": True}}, "repos": {self.main: {"tasks": {"build_to_last": False}}}}
        self.assertEqual(self.line(d), "- Build to last: off (this repo's setting)")
        self.assertEqual(settings_mod.setting_sources(self.store)["tasks.build_to_last"], "repo")
        self.assertEqual(build_to_last.on(self.store, self.task), (False, "repo"))
        d = {"everywhere": {"tasks": {"build_to_last": False}}, "repos": {self.main: {"tasks": {"build_to_last": True}}}}
        self.assertTrue(self.line(d).startswith(f"- Build to last: {WORKER}"))
        self.assertEqual(settings_mod.setting_sources(self.store)["tasks.build_to_last"], "repo")

    def test_a_reviewer_the_worker_starts_itself_gets_the_reviewers_words_through_the_line(self):
        """Herdr writes the reviewer's prompt only for a task review_records covers; else the worker writes it, and the
        line hands it the reviewer's words. Review off: the worker's words alone."""
        self.task.pop("review_records", None)
        line = self.line({"everywhere": {"tasks": {"review_rounds": 1}}})
        self.assertIn(WORKER + " A reviewer you start yourself gets this line in its prompt, word for word: " + REVIEWER,
                      line)
        self.task["review_records"] = True
        self.assertNotIn(REVIEWER, self.line({"everywhere": {"tasks": {"review_rounds": 1}}}))
        self.task.pop("review_records", None)
        self.assertNotIn(REVIEWER, self.line({}))


class TheReviewersPrompt(unittest.TestCase):
    """The prompt Herdr writes for each review round (review_records.prompt_for), on test_review_records' throwaway repo
    and fakes."""
    _r = test_review_records.ReviewedStartsAndRecords
    git, commit, reviewed = _r.git, _r.commit, _r.reviewed

    def setUp(self):
        self._r.setUp(self)
        self.file = os.path.join(self.root, "settings.json")
        p = mock.patch.object(settings_mod, "SETTINGS", self.file)
        p.start()
        self.addCleanup(p.stop)

    def prompt(self, d):
        """The prompt of a first round `reviewed` starts on a new commit."""
        with open(self.file, "w") as f:
            json.dump(d, f)
        self.commit("fixed")
        self.reviewed()
        return self.hc.calls[-1][-1]

    def test_on_by_default_the_prompt_carries_the_reviewers_words(self):
        prompt = self.prompt({})
        self.assertIn("Build to last (the person's setting, advice): " + REVIEWER, prompt)
        # before the findings contract, which stays last
        self.assertLess(prompt.index(REVIEWER), prompt.index("Your findings are your last message"))

    def test_off_the_prompt_has_none_of_them(self):
        prompt = self.prompt({"everywhere": {"tasks": {"build_to_last": False}}})
        self.assertIn("Make it say fixed.", prompt)
        for mark in MARKS:
            self.assertNotIn(mark, prompt)

    def test_a_repos_own_off_wins_over_everywhere(self):
        main = self.store.loc["folder"]
        self.assertNotIn(REVIEWER, self.prompt({"everywhere": {"tasks": {"build_to_last": True}},
                                                "repos": {main: {"tasks": {"build_to_last": False}}}}))

    def test_a_repos_own_on_wins_over_everywhere(self):
        main = self.store.loc["folder"]
        self.assertIn(REVIEWER, self.prompt({"everywhere": {"tasks": {"build_to_last": False}},
                                             "repos": {main: {"tasks": {"build_to_last": True}}}}))


class TheAssistantsNote(unittest.TestCase):
    """The Assistant's settings note (assistant_settings.rows and block, what its session is told) and the repo switch
    offer's card."""

    def setUp(self):
        import tempfile
        import shutil
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)

    def rows(self, d):
        return {r["key"]: r for r in assistant_settings.rows("demo", d, self.repo)}

    def test_on_by_default_the_note_carries_how_to_split_and_what_to_keep(self):
        row = self.rows({})["build_to_last"]
        self.assertEqual((row["label"], row["value"], row["by"]), ("Build to last", "on", None))
        note = assistant_settings.block(list(self.rows({}).values()))
        self.assertIn(ROW + "\n", note)
        self.assertLess(len(ROW), 360)   # the Assistant's bound: about 350 characters of words
        # in the Working group, after Proof, as Settings › Tasks shows it
        keys = list(self.rows({}))
        self.assertEqual(keys[keys.index("proof") + 1], "build_to_last")

    def test_off_the_note_has_none_of_them(self):
        rs = self.rows({"everywhere": {"tasks": {"build_to_last": False}}})
        self.assertEqual((rs["build_to_last"]["value"], rs["build_to_last"]["by"]), ("off", "everywhere"))
        note = assistant_settings.block(list(rs.values()))
        for mark in MARKS:
            self.assertNotIn(mark, note)

    def test_a_repos_own_value_wins_and_shows_its_source(self):
        rs = self.rows({"everywhere": {"tasks": {"build_to_last": True}},
                        "repos": {self.repo: {"tasks": {"build_to_last": False}}}})
        self.assertEqual((rs["build_to_last"]["value"], rs["build_to_last"]["by"]), ("off", "repo"))
        self.assertIn("Build to last off", rs["repos"]["text"])
        self.assertNotIn("also build to last", rs["repos"]["text"])

    def test_the_switch_offer_lists_it_under_working_in_a_few_words(self):
        text = switch_offer.text("demo", switch_offer.offer_rows("demo", {}, self.repo))
        working = next(x for x in text.split("\n") if x.startswith("- Working: "))
        self.assertIn("Build to last: on (advice: tasks build for the next change too, and reviewers read for it)", working)
        for mark in MARKS:
            self.assertNotIn(mark, text)


class TheSessionNoteAndAVision(test_project_vision.Base):
    """The Assistant's session note beside its project's vision: Claude Code keeps a hook's context whole only up to
    10,000 characters, so Build to last's row never keeps a vision out or puts the note over it."""

    def note(self, agent="codex"):
        from shepherdr_task import assistant_settings as a
        k = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.agent": agent}}
        self.patch(a, "hc_json", lambda *x: k)
        self.patch(a, "run", lambda *x, **y: None)
        self.patch(a, "space_folder", lambda space, d=None: self.main)
        note = a.session_note("t1")
        self.assertLessEqual(len(note) + a.HOOK_WORDS, a.NOTE_MAX)
        return note

    def test_without_a_vision_the_note_has_the_condensed_words(self):
        self.assertIn(ROW + "\n", self.note())

    def test_a_short_vision_stays_whole_and_the_row_names_only_the_command(self):
        from shepherdr_task import vision
        self.put(self.main, "VISION.md", test_project_vision.TEXT)
        note = self.note()
        self.assertIn("A calm tool for one developer. Never hide what agents do.", note)
        self.assertIn("- Build to last: on: run `shepherdr-task build-to-last`\n", note)
        self.assertNotIn(CONDENSED, note)
        # within the note's room, never "command" (vision.assistant_gets uses the same short row)
        self.assertNotEqual(vision.assistant_gets(self.main, "VISION.md", test_project_vision.TEXT, "sp1"), "command")
        self.use({"everywhere": {"tasks": {"build_to_last": False}}})
        self.assertIn("A calm tool for one developer.", self.note())
        self.assertIn("- Build to last: off; ", self.note())

    def test_a_vision_too_long_for_the_note_is_named_and_the_note_stays_under_the_cap(self):
        # the condensed words stay while they fit beside its fallback line, which names the folder: how long that
        # is decides it (a throwaway folder's long path doesn't leave the room)
        self.put(self.main, "VISION.md", test_project_vision.PLAIN + "A line of direction for this project.\n" * 240)
        note = self.note()   # its own check: within the cap
        self.assertIn("too long for this note): run `shepherdr-task vision --folder", note)
        self.assertIn("- Build to last: on", note)

    def test_a_long_folder_path_gives_way_to_the_short_form_never_over_the_cap(self):
        deep = os.path.join(self.main, *(["a-rather-long-folder-name-for-the-cap"] * 2))
        os.makedirs(deep)
        self.put(deep, "VISION.md", test_project_vision.PLAIN + "A line of direction for this project.\n" * 240)
        self.main = deep
        note = self.note()   # its own check: within the cap
        self.assertIn("- Build to last: on: run `shepherdr-task build-to-last`\n", note)


class TheCommand(test_project_vision.Base):
    """`shepherdr-task build-to-last --folder <repo>`: #794's full words for the Assistant, by that repo's setting."""

    def run_it(self, folder=None):
        import argparse
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build_to_last.cmd_build_to_last(argparse.Namespace(folder=folder or self.main, space=None, json=True))
        return json.loads(out.getvalue())

    def test_on_by_default_it_prints_p5_and_p6_whole(self):
        got = self.run_it()
        self.assertEqual((got["on"], got["from"], got["text"]), (True, "default", f"{SPLIT} {PROMPT} {KEEP}"))

    def test_off_it_says_so_with_none_of_the_words(self):
        self.use({"everywhere": {"tasks": {"build_to_last": False}}})
        got = self.run_it()
        self.assertEqual((got["on"], got["from"]), (False, "Everywhere"))
        self.assertNotIn("text", got)

    def test_a_repos_own_value_wins_for_that_repo(self):
        self.use({"repos": {self.main: {"tasks": {"build_to_last": False}}}})
        got = self.run_it()
        self.assertEqual((got["on"], got["from"]), (False, "repo"))
        self.assertNotIn("text", got)
        other = os.path.join(self.main, "..", "other")
        os.makedirs(other)
        self.assertTrue(self.run_it(other)["on"])   # another folder keeps the default

    def test_the_command_line_runs_it(self):
        import contextlib
        import io
        from unittest import mock
        from shepherdr_task import cli
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["shepherdr-task", "build-to-last", "--folder", self.main]), \
                contextlib.redirect_stdout(out):
            cli.main()
        self.assertIn("When you split an ask into tasks: " + SPLIT, out.getvalue())


class TheTemplatesStayUpstreams(unittest.TestCase):
    def test_no_template_holds_the_words(self):
        """The words come from build_to_last.py, never upstream's templates (fork-patch: keep them as they are)."""
        for name in os.listdir(os.path.join(ROOT, "templates")):
            with open(os.path.join(ROOT, "templates", name)) as f:
                text = f.read()
            for mark in MARKS:
                self.assertNotIn(mark, text, name)


if __name__ == "__main__":
    unittest.main()
