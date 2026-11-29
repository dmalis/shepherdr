"""Who decides a task's questions (dmalis/shepherdr#551): tasks.decides, "person" (Herdr's default, the brief as before)
or "assistant" (the worker asks every decision with `herdr-task ask` and keeps its question tool for what only the
person may decide). Everywhere's, a repo's over it, a task's own --set over both; the brief's Settings block and closing
line, herdr-task show's sources, the Assistant's settings note and the web app's Settings › Tasks row."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from herdr_task import who_decides  # noqa: E402
from herdr_task.base import Fail  # noqa: E402
import test_herdr_task  # noqa: E402  (its class reused below, never imported by name: it would run here too)




class WhoDecides(unittest.TestCase):
    _f = test_herdr_task.TaskFlow
    setUp, patch, git, commit, settings = _f.setUp, _f.patch, _f.git, _f.commit, _f.settings

    def brief(self):
        """(the Settings block with its sources, the closing line) a task gets now."""
        from herdr_task import launch
        s = self.settings_mod
        return s.settings_block(self.store, self.task, sources=True), launch.closing_line(self.store, self.task)

    def use(self, d):
        self.settings_mod = self.settings(d)

    def test_the_person_decides_by_default_and_the_brief_is_as_before(self):
        self.use({})
        block, closing = self.brief()
        self.assertIn(f"- Who decides: {who_decides.LINE['person']} (Herdr's default)", block)
        self.assertNotIn("Your Assistant decides", closing)
        self.assertIn("A decision only the person can make keeps your question tool.", closing)
        self.assertEqual(who_decides.decides(self.store, self.task), ("person", None))

    def test_the_assistant_deciding_says_ask_every_decision_and_what_stays_the_persons(self):
        self.use({"everywhere": {"tasks": {"decides": "assistant"}}})
        block, closing = self.brief()
        self.assertIn(f"- Who decides: {who_decides.LINE['assistant']} (your setting everywhere)", block)
        self.assertIn("Your Assistant decides this task's questions", closing)
        self.assertRegex(closing, r"Ask every decision .* with `\S+ ask \S+ --folder \S+` and end your turn")
        for only in ("trust, permission, sign-in or model prompt", "a provider refusing an agent", "a release",
                     "anything upstream"):
            self.assertIn(only, closing)
            self.assertIn(only, block)
        # after the ask sentence it replaces, before the hand-in rule
        self.assertLess(closing.index("keeps your question tool."), closing.index("Your Assistant decides"))
        self.assertLess(closing.index("Your Assistant decides"), closing.index("A hand-in asks nothing"))

    def test_a_repo_wins_over_everywhere_and_a_task_over_both(self):
        self.use({"everywhere": {"tasks": {"decides": "assistant"}}, "repos": {self.main: {"tasks": {"decides": "person"}}}})
        self.assertEqual(who_decides.decides(self.store, self.task)[0], "person")  # by: none, as upstream says a default
        self.assertIn("- Who decides: the person", self.brief()[0])
        self.use({"everywhere": {"tasks": {"decides": "person"}}, "repos": {self.main: {"tasks": {"decides": "assistant"}}}})
        self.assertEqual(who_decides.decides(self.store, self.task), ("assistant", "repo"))
        self.assertIn("(this repo's setting)", self.brief()[0].split("- Who decides:")[1].split("\n")[0])
        self.settings_mod.set_task(self.task, "decides", "me")
        self.assertEqual(who_decides.decides(self.store, self.task), ("person", "task"))
        self.assertIn("(set by the assistant for this task)", self.brief()[0].split("- Who decides:")[1].split("\n")[0])
        self.settings_mod.set_task(self.task, "decides", "")
        self.assertEqual(who_decides.decides(self.store, self.task), ("assistant", "repo"))
        with self.assertRaises(Fail):
            self.settings_mod.set_task(self.task, "decides", "nobody")

    def test_a_value_the_window_doesnt_write_is_the_default(self):
        self.use({"everywhere": {"tasks": {"decides": "me"}}})
        self.assertEqual(who_decides.decides(self.store, self.task), ("person", None))


class AssistantHearsIt(unittest.TestCase):
    """The Assistant's settings note: what it does with a task's asks, and a repo that sets its own."""

    def test_its_row(self):
        k, label, text, value, parts = who_decides.row({"tasks": {"decides": "assistant"}})
        self.assertEqual((k, label, value, parts), ("decides", "Who decides", "assistant", [("tasks", "decides")]))
        self.assertIn("answer it yourself", text)
        self.assertIn("hand up with `herdr-task alert` only what you can't settle", text)
        self.assertEqual(who_decides.row({"tasks": {}})[3], "person")

    def test_a_running_assistant_isnt_told_the_new_row_at_its_default(self):
        row = {"key": "decides", "value": "person"}
        self.assertEqual(who_decides.not_new([row], {"merge": "x"}), [])
        self.assertEqual(who_decides.not_new([row], {"decides": "x"}), [row])
        on = {"key": "decides", "value": "assistant"}
        self.assertEqual(who_decides.not_new([on], {"merge": "x"}), [on])
        self.assertIsNone(who_decides.not_new(None, {}))

    def test_repo_words(self):
        self.assertEqual(who_decides.repo_words({"decides": "assistant"}), "Who decides the Assistant")
        self.assertIsNone(who_decides.repo_words({}))


class Seams(unittest.TestCase):
    """What the patch relies on in upstream's files (#551): one call site each."""

    def read(self, *path):
        with open(os.path.join(ROOT, *path)) as f:
            return f.read()

    def test_the_brief_and_the_note_call_it(self):
        bin_ = ("mods", "tasks", "bin", "herdr_task")
        self.assertRegex(self.read(*bin_, "launch.py"), r"keeps your question tool\.\"\)\n\s+from \.who_decides import "
                                                         r"brief_words as decides_words.*\n\s+text \+= decides_words\(")
        self.assertIn("add(DECIDES, *decides_line(s, t, space))", self.read(*bin_, "settings.py"))
        note = self.read(*bin_, "assistant_settings.py")
        self.assertIn("who_decides.row(cfg)", note)
        self.assertIn("changed = who_decides.not_new(changed, had)", note)

    def test_the_window_writes_what_herdr_task_reads(self):
        shared = self.read("web", "shared", "decides.ts")
        self.assertEqual(re.findall(r"\['(\w+)', '[^']+'\]", shared), sorted(who_decides.LINE, reverse=True))
        self.assertIn('"decides"].includes(key)', self.read("service", "next.ts"))
        self.assertIn("<DecidesRow place={place} lv={lv} own={own} />", self.read("web", "src", "settings.tsx"))


if __name__ == "__main__":
    unittest.main()
