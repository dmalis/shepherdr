"""Approvals, once Who decides (dmalis/shepherdr#551, #603): tasks.decides, "assistant" (Auto, Shepherdr's default since
2026-12-03: the worker asks every decision with `shepherdr-task ask` and keeps its question tool for what only the
person may decide). Everywhere's, a repo's over it, a task's own --set over both; the brief's Settings block and closing
line, shepherdr-task show's sources, the Assistant's settings note and the web app's Settings › Tasks row."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import who_decides  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
import test_task_delivery  # noqa: E402
import test_task_schedules  # noqa: E402




class WhoDecides(unittest.TestCase):
    _f = test_task_delivery.TaskFlow
    setUp, patch, git, commit, settings = _f.setUp, _f.patch, _f.git, _f.commit, _f.settings

    def brief(self):
        """(the Settings block with its sources, the closing line) a task gets now: its closing line first, as
        launch.brief and handoff write them."""
        from shepherdr_task import launch
        closing = launch.closing_line(self.store, self.task)
        return self.settings_mod.settings_block(self.store, self.task, sources=True), closing

    def use(self, d):
        self.task.pop("brief_decides", None)  # a task whose brief is written now
        self.settings_mod = self.settings(d)

    def test_auto_is_the_default_and_ask_me_keeps_the_brief_as_before(self):
        self.use({})
        block, closing = self.brief()
        self.assertIn(f"- Approvals: {who_decides.LINE['assistant']} (Herdr's default)", block)
        self.assertIn("Your Assistant decides", closing)
        self.assertEqual(who_decides.decides(self.store, self.task), ("assistant", None))
        self.use({"everywhere": {"tasks": {"decides": "person"}}})
        block, closing = self.brief()
        self.assertIn(f"- Approvals: {who_decides.LINE['person']} (your setting everywhere)", block)
        self.assertNotIn("Your Assistant decides", closing)
        self.assertIn("A decision only the person can make keeps your question tool.", closing)
        self.assertEqual(who_decides.decides(self.store, self.task), ("person", "all"))
        # #833 (Feedback 60): the ask line names its limits up front, and where a decision's context goes
        self.assertIn("the question one line of at most 300 characters, each choice at most 40", closing)
        self.assertIn("`--context \"<the numbers, each option's cost>\"` (at most 1500 characters)", closing)

    def test_the_assistant_deciding_says_ask_every_decision_and_what_stays_the_persons(self):
        self.use({"everywhere": {"tasks": {"decides": "assistant"}}})
        block, closing = self.brief()
        self.assertIn(f"- Approvals: {who_decides.LINE['assistant']} (Herdr's default)", block)
        self.assertIn("Your Assistant decides this task's questions", closing)
        self.assertRegex(closing, r"Ask every decision .* with `\S+ ask \S+ --folder \S+` and end your turn")
        for only in ("trust, permission, sign-in or model prompt", "a provider refusing an agent", "a release",
                     "anything upstream"):
            self.assertIn(only, closing)
            self.assertIn(only, block)
        # after the ask sentence it replaces, before the hand-in rule
        self.assertLess(closing.index("keeps your question tool."), closing.index("Your Assistant decides"))
        self.assertLess(closing.index("Your Assistant decides"), closing.index("A hand-in asks nothing"))
        self.assertIn("List what it decided for you in your ready details, under \"Decided without you\".", closing)

    def test_herdr_task_config_shows_it_and_its_source(self):
        """Review's follow-up: shepherdr-task config lists every key in DEFAULTS, with where it comes from."""
        self.use({})
        self.assertEqual(self.settings_mod.DEFAULTS["tasks"][who_decides.KEY], who_decides.DEFAULT)
        self.assertEqual(self.settings_mod.settings_for(self.store)["tasks"]["decides"], "assistant")
        self.assertEqual(self.settings_mod.setting_sources(self.store)["tasks.decides"], "default")
        self.use({"everywhere": {"tasks": {"decides": "assistant"}}})
        self.assertEqual(self.settings_mod.settings_for(self.store)["tasks"]["decides"], "assistant")
        self.assertEqual(self.settings_mod.setting_sources(self.store)["tasks.decides"], "Everywhere")
        self.use({"everywhere": {"tasks": {"decides": "assistant"}}, "repos": {self.main: {"tasks": {"decides": "person"}}}})
        self.assertEqual(self.settings_mod.setting_sources(self.store)["tasks.decides"], "repo")
        self.assertEqual(self.settings_mod.settings_for(self.store)["tasks"]["decides"], "person")

    def test_a_repo_wins_over_everywhere_and_a_task_over_both(self):
        self.use({"everywhere": {"tasks": {"decides": "assistant"}}, "repos": {self.main: {"tasks": {"decides": "person"}}}})
        self.assertEqual(who_decides.decides(self.store, self.task)[0], "person")  # by: none, as upstream says a default
        self.assertIn("- Approvals: the person", self.brief()[0])
        self.use({"everywhere": {"tasks": {"decides": "person"}}, "repos": {self.main: {"tasks": {"decides": "assistant"}}}})
        # Auto is the default, so a layer that sets it shows as the default (by_layer names only a value that differs)
        self.assertEqual(who_decides.decides(self.store, self.task), ("assistant", None))
        self.assertIn("(Herdr's default)", self.brief()[0].split("- Approvals:")[1].split("\n")[0])
        self.settings_mod.set_task(self.task, "decides", "me")
        # what its brief said holds until its next brief (KeptFromItsBrief)
        self.assertEqual(who_decides.decides(self.store, self.task), ("assistant", None))
        self.assertIn("(set for this task before Shepherdr asked the person)", self.brief()[0].split("- Approvals:")[1].split("\n")[0])
        self.assertEqual(who_decides.decides(self.store, self.task), ("person", "task"))
        self.settings_mod.set_task(self.task, "decides", "")
        self.brief()
        self.assertEqual(who_decides.decides(self.store, self.task), ("assistant", None))
        with self.assertRaises(Fail):
            self.settings_mod.set_task(self.task, "decides", "nobody")

    def github_news(self):
        """The notice a Ready task's worker gets for a review comment on its pull request."""
        from shepherdr_task import base, ghnews
        self.patch(ghnews, "resting", lambda s, t: {"address": "t1"})
        self.patch(ghnews, "log_tail", lambda repo, rid: None)
        self.patch(ghnews, "pr_comments", lambda repo, n: [{"id": "c1", "who": "someone", "body": "Should this be a menu?",
                                                            "url": "u", "at": base.now()}])
        self.task.update(state="ready", ready_at=base.now() - 1000, pr={"number": 7, "repo": "o/r", "url": "u"})
        ghnews.pr_news(self.store, self.task, {"state": "OPEN", "headRefOid": "abc", "statusCheckRollup": []}, {})
        return self.task["pr"].get("news", {}).get("text", "")

    def test_github_news_after_ready_asks_the_assistant_and_the_ask_takes_it_back_to_work(self):
        """Review finding: a review comment on a Ready task's pull request told the worker to ask the person, and its
        typed ask was refused while Ready."""
        self.use({"everywhere": {"tasks": {"decides": "person"}}})
        self.assertIn("Anything else: ask the person with your CLI's question tool", self.github_news())
        self.assertFalse(who_decides.ask_from_ready(self.store, self.task), "the person decides: as before")
        self.assertEqual(self.task["state"], "ready")
        self.use({"everywhere": {"tasks": {"decides": "assistant"}}})
        news = self.github_news()
        self.assertIn("Should this be a menu?", news)
        self.assertIn("Anything else: ask your Assistant with your brief's `shepherdr-task ask` command", news)
        self.assertNotIn("ask the person with your CLI's question tool", news)
        self.assertTrue(who_decides.ask_from_ready(self.store, self.task))
        self.assertEqual(self.task["state"], "running")
        self.assertEqual(self.task["back"]["why"], "its agent asked its Assistant")
        self.assertNotIn("auto", self.task["back"], "stays Working while its ask waits")

    def test_the_session_note_says_it_again_after_a_compaction(self):
        """Review finding: the note a compacted worker gets repeats the hand-in rule (the question tool) and said nothing
        of the Assistant deciding. Its terminal carries the label from its start; the note then says it after the rule."""
        from shepherdr_task import reply_note
        self.use({"everywhere": {"tasks": {"decides": "person"}}})
        self.assertEqual(who_decides.labels(self.store, self.task), [])
        self.use({"repos": {self.main: {"tasks": {"decides": "assistant"}}}})
        self.assertEqual(who_decides.labels(self.store, self.task), ["--label", "shepherdr.decides=assistant"])
        worker = {"labels": {"shepherdr.task": "SHEP-1", "shepherdr.decides": "assistant"}}
        note = reply_note.session_words(worker, False)
        self.assertLess(note.index("ask with your CLI's question tool before ready"), note.index("Your Assistant decides"))
        self.assertIn("the hand-in rule above too", note)
        self.assertIn("anything upstream", note)
        self.assertNotIn("Your Assistant decides", reply_note.session_words({"labels": {"shepherdr.task": "SHEP-1"}}, False))
        # the brief: its override names the hand-in rule that follows it
        self.assertIn("the hand-in rule below and GitHub news after ready too", self.brief()[1])

    def test_a_value_the_window_doesnt_write_is_the_default(self):
        self.use({"everywhere": {"tasks": {"decides": "me"}}})
        self.assertEqual(who_decides.decides(self.store, self.task), ("assistant", None))


class KeptFromItsBrief(unittest.TestCase):
    """Final check's finding: a setting changed after a task's brief was written split it (its note said the Assistant,
    GitHub news and a Ready ask the person). What its brief said is kept on the task; the real ask command on a Ready
    task, a real task list on disk (TypedAsks' harness; hc, the caller's labels and delivery faked)."""
    _t = test_task_schedules.TypedAsks
    run_cmd, add, task, setUp, edit, caller_now, ask, store_key = (_t.run_cmd, _t.add, _t.task, _t.setUp, _t.edit,
                                                                   _t.caller_now, _t.ask, _t.store_key)

    def settings_file(self, d):
        import json
        with open(os.path.join(self.tmp, "settings.json"), "w") as f:
            json.dump(d, f)

    def test_its_briefs_value_holds_for_github_news_and_its_ask_after_ready(self):
        from shepherdr_task import launch
        self.settings_file({"everywhere": {"tasks": {"decides": "assistant"}}})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertIn("Your Assistant decides", launch.closing_line(s, t))   # its brief is written
        self.settings_file({"everywhere": {"tasks": {"decides": "person"}}})       # then the setting changes
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertEqual(t["brief_decides"], {"value": "assistant"})
            self.assertEqual(who_decides.decides(s, t), ("assistant", None))
            self.assertIn("ask your Assistant", who_decides.github_words(s, t))
            self.assertEqual(who_decides.labels(s, t), ["--label", "shepherdr.decides=assistant"])
        self.edit(state="ready", ready_at=1)
        out = self.ask()
        self.assertEqual(out["task"], self.ref)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertEqual(t["state"], "running")
            self.assertEqual(t["ask"]["q"], "Rename the flag or keep it?")
            # a fresh brief (a task started now) gets today's: the person
            self.assertNotIn("Your Assistant decides", launch.closing_line(s, t))
            self.assertEqual(who_decides.decides(s, t), ("person", "all"))

    def test_its_own_set_after_the_brief_and_show_keep_to_the_brief(self):
        """Round 2's findings: `edit --set decides=person` after an Assistant-decides brief made a Ready ask fail, and
        `show` said today's setting while the worker's brief, label and GitHub news said its Assistant. dmalis/shepherdr#617
        changed the rule: the person's own change applies from the task's next decision, with no new brief, so
        routing, show and its card read one value; a Ready ask still works."""
        from shepherdr_task import launch
        from cmdspace import commands
        self.settings_file({"repos": {self.folder: {"tasks": {"decides": "assistant"}}}})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            launch.closing_line(s, s.find(self.ref))   # its brief is written
        self.run_cmd(commands.cmd_edit, id=self.ref, set=["decides=person"])
        self.settings_file({"repos": {self.folder: {"tasks": {"decides": "person"}}}})

        def shown():
            v = self.run_cmd(commands.cmd_show, id=self.ref)
            return next(x for x in v["settings"] if x["label"] == "Approvals")
        row = shown()
        self.assertEqual((row["value"], row["by"]), ("person", "task"))
        self.edit(state="ready", ready_at=1)
        self.ask()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertEqual(t["state"], "running")
            self.assertEqual(t["set"]["decides"], "person")
            self.assertNotIn("Your Assistant decides", launch.closing_line(s, t))   # a handoff now: its own --set
        row = shown()
        self.assertEqual((row["value"], row["by"]), ("person", "task"))

    def told(self):
        """The news line the space's Assistant gets for the task's open typed ask."""
        from shepherdr_task import news
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            return news.news_line(s, t, {"needs": "reply", "why": t["ask"]["q"]}, "waiting")

    def test_a_typed_ask_carries_the_rule_whatever_the_assistants_own_setting(self):
        """Round 3's finding: Everywhere's Assistant (person) answers a repo's task (assistant) without the rule of
        what still goes to the person. The ask's line carries it, by what the task's brief said."""
        from shepherdr_task import launch
        self.settings_file({"everywhere": {"tasks": {"decides": "person"}},
                            "repos": {self.folder: {"tasks": {"decides": "assistant"}}}})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            launch.closing_line(s, s.find(self.ref))
        self.ask()
        line = self.told()
        self.assertIn('ask="typed"', line)
        self.assertIn("· Its Assistant decides this task's questions: answer it yourself; a choice the person would "
                      "notice (what the product does, how it looks or feels, what it costs them)", line)
        self.assertIn("as one question with your recommendation first; a purely technical one you settle", line)
        self.assertLess(line.index("Its Assistant decides"), line.index("Answer with shepherdr-task answer"))

    def test_a_typed_ask_the_person_decides_is_as_before(self):
        from shepherdr_task import launch
        self.settings_file({"everywhere": {"tasks": {"decides": "person"}}})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            launch.closing_line(s, s.find(self.ref))
        self.ask()
        line = self.told()
        self.assertNotIn("Its Assistant decides", line)
        self.assertIn("is waiting: Rename the flag or keep it? · Answer with shepherdr-task answer", line)

    def test_a_task_started_before_this_setting_keeps_the_person(self):
        """Round 3's follow-up: a task whose brief predates the setting (an agent, no kept value) was told the person's
        question tool, and its terminal has no label: GitHub news and a Ready ask keep it, until its next brief."""
        from shepherdr_task import launch
        self.settings_file({"everywhere": {"tasks": {"decides": "assistant"}}})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertNotIn("brief_decides", t)
            self.assertEqual(who_decides.decides(s, t), ("person", None))
            self.assertIsNone(who_decides.github_words(s, t))
            self.assertEqual(who_decides.labels(s, t), [])
        self.edit(state="ready", ready_at=1)
        with self.assertRaises(Fail):
            self.ask()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertIn("Your Assistant decides", launch.closing_line(s, t))   # its next brief or handoff
            self.assertEqual(who_decides.decides(s, t), ("assistant", None))

    def test_a_ready_task_the_person_decides_for_still_cant_ask(self):
        self.settings_file({"everywhere": {"tasks": {"decides": "person"}}})
        self.edit(state="ready", ready_at=1)
        with self.assertRaises(Fail) as e:
            self.ask()
        self.assertIn("isn't being worked on now (ready)", str(e.exception))


class AssistantHearsIt(unittest.TestCase):
    """The Assistant's settings note: what it does with a task's asks, and a repo that sets its own."""

    def test_its_row(self):
        k, label, text, value, parts = who_decides.row({"tasks": {"decides": "assistant"}})
        self.assertEqual((k, label, value, parts), ("decides", "Approvals", "assistant", [("tasks", "decides")]))
        self.assertIn("answer it yourself", text)
        # the person's addition: a choice they would notice still goes to them, one question, recommendation first;
        # technical ones it settles, listed in the pull request
        self.assertIn("A choice between ways the person would notice (what the product does, how it looks or feels, "
                      "what it costs them) that the repo's docs and their earlier decisions don't settle still goes to "
                      "them with `shepherdr-task alert`, as one question with your recommendation first", text)
        self.assertIn("purely technical ones you settle, and the task lists them in its pull request as decided "
                      "without the person", text)
        self.assertIn("anything upstream stay the person's", text)
        self.assertEqual(who_decides.row({"tasks": {}})[3], "assistant")

    def test_a_running_assistant_isnt_told_the_new_row_at_its_default(self):
        row = {"key": "decides", "value": "person"}
        self.assertEqual(who_decides.not_new([row], {"merge": "x"}), [])
        self.assertEqual(who_decides.not_new([row], {"decides": "x"}), [row])
        on = {"key": "decides", "value": "assistant"}
        self.assertEqual(who_decides.not_new([on], {"merge": "x"}), [on])
        self.assertIsNone(who_decides.not_new(None, {}))

    def test_repo_words(self):
        self.assertEqual(who_decides.repo_words({"decides": "assistant"}), "the Assistant decides")
        self.assertIsNone(who_decides.repo_words({}))


class Seams(unittest.TestCase):
    """What the patch relies on in upstream's files (#551): one call site each."""

    def read(self, *path):
        with open(os.path.join(ROOT, *path)) as f:
            return f.read()

    def test_the_brief_and_the_note_call_it(self):
        bin_ = ("mods", "tasks", "bin", "shepherdr_task")
        self.assertRegex(self.read(*bin_, "launch.py"), r"keeps your question tool\.\"\)\n\s+from \.who_decides import "
                                                         r"brief_words as decides_words.*\n\s+text \+= decides_words\(")
        self.assertIn("add(DECIDES, *decides_line(s, t, space))", self.read(*bin_, "settings.py"))
        note = self.read(*bin_, "assistant_settings.py")
        self.assertIn("who_decides.row(cfg)", note)
        self.assertIn("changed = who_decides.not_new(changed, had)", note)
        self.assertRegex(self.read(*bin_, "asks.py"), r"ask_from_ready\(s, t\)\n\s+if t\[\"state\"\] != \"running\":")
        self.assertIn("Anything else: \" + (github_words(s, t) or", self.read(*bin_, "ghnews.py"))
        self.assertIn("return HANDIN + (\" \" + decides if decides else \"\")", self.read(*bin_, "reply_note.py"))
        # a typed ask's words (news.typed_words): its waiting line, and its line told on its own (feedback 5e26511521)
        news = self.read(*bin_, "news.py")
        self.assertRegex(news, r"Choices: .*\n(\s+if .*\n\s+from \.landing import review_left.*\n\s+text \+= "
                               r"review_left\(s, t\)\n)?.*import ask_words.*\n\s+return text \+ ask_words\(s, t\)\n")
        self.assertRegex(news, r"kind \+= ' ask=\"typed\"'\n\s+text = typed_words\(s, t, text\)\n"
                               r"\s+if event == \"waiting\" and w and w.get\(\"kind\"\) == \"reply\"")
        self.assertIn("text = typed_words(s, t, f\"{s.name(t)} is waiting: {a.get('q') or ''}\")", news)
        self.assertRegex(self.read(*bin_, "launch.py"), r"labels \+= \[\"--label\", f\"shepherdr.role=\{role\}\"\]\n\s+else:\n"
                                                         r"(\s+#.*\n|\s+from \.who_decides import .*\n)+\s+labels \+= decides_labels\(s, task\)")

    def test_the_window_writes_what_herdr_task_reads(self):
        shared = self.read("web", "shared", "decides.ts")
        self.assertEqual(re.findall(r"\['(\w+)', '[^']+'\]", shared), sorted(who_decides.LINE)   # Auto first, as Settings shows it)
        self.assertRegex(self.read("service", "next.ts"), r'"decides"(,\s*(\.\.\.)?\w+)*\]\.includes\(key\)')
        self.assertIn("<DecidesRow place={place} lv={lv} own={own} />", self.read("web", "src", "settings.tsx"))


if __name__ == "__main__":
    unittest.main()
