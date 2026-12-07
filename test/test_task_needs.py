"""Needs you: asks, waits and the news that tells the Assistant and the person."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import time
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
from task_kit import Store, URGENT_HC


class AssistantSettings(unittest.TestCase):
    """SHEP-42/SHEP-49: a space's Assistant is told its settings (Reactions among them): the block its
    session gets at the start, and the one message a running one gets when some change. A throwaway
    settings file and state; hc is faked (its terminals are dicts), nothing is sent."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.settings as settings
        import shepherdr_task.assistant_settings as aset
        import shepherdr_task.news as news
        self.settings, self.aset, self.news = settings, aset, news
        self.dir = tempfile.mkdtemp()
        self.file = os.path.join(self.dir, "shepherdr.json")
        self.terminals, self.labelled, self.sent = {}, [], []

        def hc_json(*args):
            return self.terminals.get(args[1]) if args[0] == "get" else None

        def run(args, **_):
            if args[:2] == ["hc", "label"]:
                k, v = args[3].split("=", 1)
                self.terminals[args[2]].setdefault("labels", {})[k] = v
                self.labelled.append((args[2], args[3]))
            return subprocess.CompletedProcess(args, 0, "", "")

        for target, name, value in [
            (settings, "SETTINGS", self.file), (aset, "SETTINGS", self.file),
            (aset, "STATE", os.path.join(self.dir, ".assistant-settings.json")), (aset, "hc_json", hc_json),
            (aset, "run", run), (aset.reactions, "run", run),
            (aset, "coordinators", lambda: list(self.terminals)),
            (news, "news_send", lambda addr, text, **k: self.sent.append((addr, text)) or True),
        ]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def write(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)
        # a change the pass looks at at once (the file's time), as the window's or the web's save
        self.saves = getattr(self, "saves", 0) + 1
        os.utime(self.file, (1700000000 + self.saves, 1700000000 + self.saves))

    def assistant(self, addr="t5", space="sp1", turn=3, **labels):
        self.terminals[addr] = {"state": "live", "turn": turn, "labels": {"shepherdr.role": "coordinator", "shepherdr.space": space, **labels}}

    def line(self, note, label):
        return next(x for x in note.split("\n") if x.startswith(f"- {label}: "))

    def test_reactions_on_by_default_everywhere_and_a_space_sets_its_own(self):
        self.assertTrue(self.settings.DEFAULTS["agents"]["reactions"])
        self.assertTrue(self.settings.reactions_on("sp1"))
        self.write({"everywhere": {"agents": {"reactions": False}}, "spaces": {"sp2": {"agents": {"reactions": True}}}})
        self.assertFalse(self.settings.reactions_on("sp1"))
        self.assertTrue(self.settings.reactions_on("vm/sp2"))
        self.assertFalse(self.settings.reactions_on(None))

    def test_the_assistants_reactions_from_before_still_apply(self):
        """SHEP-48: SHEP-42 kept it as assistant.reactions: read where a layer has no agents.reactions (the
        window and the web app move it on their next change), in reactions_on and the Assistant's block."""
        self.write({"everywhere": {"assistant": {"reactions": False}}, "spaces": {"sp2": {"assistant": {"reactions": True}},
                                                                                 "sp3": {"assistant": {"reactions": True}, "agents": {"reactions": False}}}})
        self.assertFalse(self.settings.reactions_on("sp1"))
        self.assertTrue(self.settings.reactions_on("sp2"))
        self.assertFalse(self.settings.reactions_on("sp3"))
        self.assistant("t5", "sp2")
        self.assertIn("- Reactions: on", self.aset.session_note("t5"))
        self.assistant("t6", "sp3")
        self.assertIn("- Reactions: off (never react to the person's messages); set for this space", self.aset.session_note("t6"))
        self.write({"everywhere": {"assistant": {"reactions": False}, "agents": {"reactions": True}}})
        self.assertTrue(self.settings.reactions_on("sp1"))

    def test_the_block_by_default(self):
        self.assistant()
        note = self.aset.session_note("t5")
        self.assertTrue(note.startswith("Your settings: "))
        # #603: Shepherdr's defaults are Prototype's (Merge on its own when checks pass, Proof off)
        for label, words in [("Review", "off"), ("Merge", "on its own when checks pass"), ("Proof", "off"), ("Preset", "Prototype"), ("Task agent", "claude"),
                             ("Base branch", "the folder's checked-out branch"), ("Worktrees", "on"),
                             ("Task notes", "none"), ("Before the agent starts", "none"), ("Reactions", "on"),
                             ("Feedback offers", "on (offer once to file a Shepherdr problem as an issue on eliasstravik/shepherdr")]:
            self.assertTrue(self.line(note, label).startswith(f"- {label}: {words}"), self.line(note, label))
        # nothing differs from Herdr's default: no line says who set it
        self.assertNotIn("; set for", note)
        self.assertNotIn("; your setting", note)
        self.assertEqual(len(note.split("\n")), 27)  # head, 23 lines (Preset: layer 17a; Build to last: dmalis/shepherdr#794, When review isn't fully green, Ask me first for, Daily note, Repo switches: #730 slice 4, Who decides: dmalis/shepherdr#551, Rounds the Assistant may add: #617, Suggested replies, Urgent tasks: dmalis/shepherdr#119, Asking the person, Answering a task's wait, Repo settings), briefs that work as written (dmalis/shepherdr#442), how to use a project vision (dmalis/shepherdr#581), the Reactions guide
        self.assertIn("- Repo settings: none (every repo has the task lines above)", note)
        self.assertIn("the task lines below are Everywhere's", note)
        from shepherdr_task.reply_note import SETTINGS_ON  # dmalis/shepherdr#499: the brief's line, one rule
        self.assertIn("- Suggested replies: " + SETTINGS_ON + "\n", note)

    def test_after_clear_or_compact_it_is_pointed_back_at_its_instructions(self):
        """An Assistant's instructions are its first message: after /clear (gone) or /compact (only a summary) its
        SessionStart hook says where they are, first; a start or resume doesn't, nor does any other agent."""
        from unittest import mock
        tpl = os.path.join(self.dir, "templates")
        os.makedirs(tpl)
        with open(os.path.join(tpl, "assistant.md"), "w") as f:
            f.write("---\nname: assistant\n---\nYou are Shepherdr.\n")
        self.assistant()
        self.terminals["t9"] = {"state": "live", "labels": {"shepherdr.task": "SHOP-1"}}
        with mock.patch.object(self.aset, "TEMPLATES", tpl):
            for source in ("clear", "compact"):
                note = self.aset.session_note("t5", source)
                first = note.split("\n")[0]
                self.assertIn(f"read them again in full from {tpl}/assistant.md", first)
                self.assertIn("cleared" if source == "clear" else "compacted", first)
                self.assertTrue(note.split("\n")[1].startswith("Your settings: "))
            for source in ("startup", "resume", "fork", None):
                self.assertTrue(self.aset.session_note("t5", source).startswith("Your settings: "), source)
            self.assertNotIn("starting instructions", self.aset.session_note("t9", "clear"))

    def test_the_block_for_a_space_with_its_own(self):
        """SHEP-335: the task lines are the repo's the space sits on (repos[<folder>]), its own lines (Reactions) the
        space's; a space elsewhere (root on /) gets Everywhere's task lines and sees the repo's in Repo settings."""
        shop = os.path.realpath(tempfile.mkdtemp())
        self.write({"everywhere": {"tasks": {"review_rounds": 2, "merge": "checks", "proof": True}, "assistant": {"reactions": True}},
                    "repos": {shop: {"tasks": {"base": "dev", "start_notes": "bun install", "max_running": 3, "worktrees": False,
                                               "setup": "ln -s ../node_modules ."},
                                     "worker": {"agent": "codex", "model": "gpt-5", "effort": "high"},
                                     "reviewer": {"agent": "claude", "model": "opus"}}},
                    "spaces": {"sp1": {"folder": shop, "assistant": {"reactions": False}},
                               "sp2": {"folder": "/", "tasks": {"merge": "auto"}}}})
        self.assistant()
        note = self.aset.session_note("t5")
        self.assertIn(f"the task lines below are {shop}'s", note)
        self.assertEqual(self.line(note, "Review"), "- Review: on, at most 2 rounds, must fix major and up (blocker, major), reviewer claude, model opus; this repo's setting")
        self.assertEqual(self.line(note, "Merge"), "- Merge: on its own when checks pass")   # #603: the default now
        self.assertEqual(self.line(note, "Proof"), "- Proof: on; your setting everywhere")
        self.assertEqual(self.line(note, "Task agent"), "- Task agent: codex, model gpt-5, effort high; this repo's setting")
        self.assertIn("- Base branch: dev ", note)
        self.assertIn("- Worktrees: off (tasks work in the folder itself); this repo's setting", note)
        self.assertIn(f"- Repo settings: {shop}: Task agent codex, model gpt-5, effort high, Reviewer claude, model opus, Base branch dev, also", note)
        self.assertNotIn("Tasks at once", note)
        self.assertIn("- Task notes: start notes set", note)
        self.assertIn("- Before the agent starts: ln -s ../node_modules . (runs in each new worktree first", note)
        self.assertIn("- Reactions: off", note)
        self.assertIn("never react", note.split("\n")[-1])
        self.assertNotIn("👀", note)
        labels = self.terminals["t5"]["labels"]
        self.assertEqual(labels["shepherdr.reactions"], "off")
        self.assertEqual(sorted(self.aset.parse(labels["shepherdr.settings"])),
                         sorted(["review", "merge", "decides", "extra_rounds", "proof", "agent", "base", "worktrees", "notes", "setup", "reactions", "suggestions", "feedback", "urgent", "asking", "answers", "repos", "not_green", "ask_first", "daily_note", "switch_offer", "build_to_last", "preset"]))   # 17a: Preset
        # a space on / (root), its file not moved yet: its task values are the / folder's, not the shop repo's
        self.assistant("t6", "sp2")
        other = self.aset.session_note("t6")
        self.assertIn("- Merge: right away, an older setting kept (Shepherdr merges a ready task at once, waiting only on checks its base branch requires); this repo's setting", other)
        self.assertIn("the task lines below are /'s", other)
        self.assertIn(f"- Repo settings: {shop}: ", other)
        # moved (repos), root sits on no repo of its own: Everywhere's task lines, and the repos listed with theirs
        self.write({"everywhere": {"tasks": {"merge": "checks"}}, "repos": {shop: {"tasks": {"merge": "auto"}}},
                    "spaces": {"sp2": {"folder": "/"}}})
        other = self.aset.session_note("t6")
        self.assertIn("- Merge: on its own when checks pass\n", other)   # #603: the default now
        self.assertIn("the task lines below are Everywhere's", other)
        self.assertIn(f"- Repo settings: {shop}: Merge right away, an older setting kept\n", other)
        self.assertIn("- Reactions: on", other)
        self.assertIn("👀", other)

    def test_only_assistants_get_the_block_other_agents_reactions_only(self):
        self.terminals["t9"] = {"state": "live", "labels": {"shepherdr.task": "SHEP-1"}}
        note = self.aset.session_note("t9")
        self.assertNotIn("Your settings", note)
        from shepherdr_task.feedback import AGENT_NOTE
        from shepherdr_task.reply_note import FORM, HANDIN
        # and Feedback (SHEP-78), on by default; a task's agent: its hand-in and replies (dmalis/shepherdr#42)
        self.assertEqual(note, self.aset.reactions.GUIDE + "\n" + AGENT_NOTE + "\n" + HANDIN + " " + FORM)
        self.assertEqual(self.terminals["t9"]["labels"], {"shepherdr.task": "SHEP-1", "shepherdr.reactions": "on"})
        self.assertEqual(self.aset.session_note("nope"), "")  # not a terminal here

    def test_the_hook_text_is_json_ready(self):
        import contextlib
        import io
        self.assistant()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.aset.cmd_session_note(type("A", (), {"terminal": "t5"})())
        ctx = json.loads('{"c":"base.' + out.getvalue() + '"}')["c"]
        self.assertTrue(ctx.startswith("base. Your settings: "))
        self.assertIn("\n- Review: off\n", ctx)
        self.assertIn('<hc react="👀"', ctx)

    def test_a_running_assistant_is_told_once_what_changed_in_one_message(self):
        self.assistant()
        self.aset.session_note("t5")
        quiet = {}
        self.aset.settings_pass({}, quiet)
        self.assertEqual(self.sent, [])  # told at its start already
        self.write({"everywhere": {"tasks": {"review_rounds": 3}}, "spaces": {"sp1": {"assistant": {"reactions": False}}}})
        report = {}
        self.aset.settings_pass(report, quiet)
        self.assertEqual(len(self.sent), 1)
        lines = self.sent[0][1].split("\n")
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r'^<shepherdr-setting name="review" value="on" scope="everywhere">Review is now on, at most 3 rounds[^<]*'
                                   r'; your setting everywhere\. Tasks you add from now on get it; running ones keep their brief\.</shepherdr-setting>$')
        self.assertRegex(lines[1], r'^<shepherdr-setting name="reactions" value="off" scope="space">Reactions are now off[\s\S]*<hc no-reply/>\.</shepherdr-setting>$')
        self.assertEqual(report["settings"], [{"to": "t5", "changed": ["review", "reactions"]}])
        self.assertEqual(self.terminals["t5"]["labels"]["shepherdr.reactions"], "off")

    def test_old_instructions_are_ignored_and_a_told_assistant_hears_once_they_are_gone(self):
        """SHEP-319: Settings › Instructions is gone. A file still holding them (or a stored Autopilot or Tasks-at-once)
        breaks nothing and none of it reaches the block; an Assistant told some before is told once they no longer
        apply, one never told any hears nothing."""
        self.write({"everywhere": {"instructions": "Write British English.", "autopilot": {"every": "every 30 minutes"}, "tasks": {"max_running": 2}},
                    "spaces": {"sp1": {"instructions": "This shop sells tea."}, "sp2": {"autopilot": {"direction": "x"}}}})
        self.assistant()
        note = self.aset.session_note("t5")
        for gone in ("every 30 minutes", "Tasks at once", "- Instructions", "British", "sells tea"):   # 3.1's Autopilot (not 17a's advice)
            self.assertNotIn(gone, note)
        self.assertNotIn("instructions", self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"]))
        # two running Assistants labelled by an older shepherdr-task: t5 was told some, t6 none
        import hashlib
        told = self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"])
        self.terminals["t5"]["labels"]["shepherdr.settings"] = ",".join(f"{k}:{v}" for k, v in {**told, "instructions": hashlib.sha1(b"x").hexdigest()[:6]}.items())
        self.assistant("t6", "sp2")
        self.aset.session_note("t6")
        self.terminals["t6"]["labels"]["shepherdr.settings"] += f",instructions:{self.aset.NO_INSTRUCTIONS}"
        self.aset.settings_pass({}, {})
        self.assertEqual([a for a, _ in self.sent], ["t5"])
        self.assertIn('<shepherdr-setting name="instructions" value="off"', self.sent[0][1])
        self.assertIn(self.aset.INSTRUCTIONS_GONE, self.sent[0][1])
        self.assertIn(self.aset.NOTICE_END, self.sent[0][1])
        self.write({"everywhere": {"instructions": "Write American English."}})
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)  # once; a changed old key says nothing

    def test_a_save_that_changes_nothing_for_it_says_nothing(self):
        self.write({"everywhere": {"tasks": {"merge": "checks"}}})
        self.assistant()
        self.aset.session_note("t5")
        # the same values saved again
        self.write({"everywhere": {"tasks": {"merge": "checks"}}})
        self.aset.settings_pass({}, {})
        # another space's change, and Everywhere's where this space sets its own
        self.write({"everywhere": {"tasks": {"merge": "checks"}}, "spaces": {"sp2": {"tasks": {"merge": "auto"}}}})
        self.aset.settings_pass({}, {})
        shop = os.path.realpath(tempfile.mkdtemp())
        self.write({"everywhere": {"tasks": {"merge": "checks"}, "worker": {"agent": "codex"}},
                    "spaces": {"sp1": {"folder": shop, "worker": {"agent": "claude", "model": "opus"}}}})
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)  # only the last: sp1's repo's own agent (a file not moved yet: the space's)
        self.assertIn('name="agent" value="claude/opus" scope="repo"', self.sent[0][1])
        self.write({"everywhere": {"tasks": {"merge": "checks"}, "worker": {"agent": "codex"}},
                    "spaces": {"sp1": {"folder": shop, "worker": {"agent": "claude", "model": "opus"}}}})
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)

    def test_back_to_the_default_says_so(self):
        self.write({"everywhere": {"tasks": {"proof": True}}})
        self.assistant()
        self.aset.session_note("t5")
        self.write({})
        self.aset.settings_pass({}, {})
        self.assertIn('<shepherdr-setting name="proof" value="off" scope="everywhere">Proof is now off; Herdr\'s default.', self.sent[0][1])

    def test_one_started_before_gets_the_whole_block_once_it_has_had_a_turn(self):
        self.assistant("t5", "sp1", **{"shepherdr.reactions": "on"})
        self.assistant("t6", "sp2")
        self.assistant("t7", "sp1", turn=0)  # just started: its hook tells it
        self.write({"spaces": {"sp2": {"assistant": {"reactions": True}}}})
        self.aset.settings_pass({}, {})
        self.assertEqual([a for a, _ in self.sent], ["t5", "t6"])
        self.assertTrue(self.sent[0][1].startswith('<shepherdr-setting name="all">Your settings: '))
        self.assertNotIn("👀", self.sent[0][1])  # taught reactions already
        self.assertIn("👀", self.sent[1][1])
        self.assertNotIn("shepherdr.settings", self.terminals["t7"]["labels"])
        self.write({"spaces": {"sp2": {"assistant": {"reactions": True}}}})
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 2)

    def test_busy_with_the_person_tries_again_next_time(self):
        from unittest import mock
        self.assistant()
        self.aset.session_note("t5")
        self.write({"everywhere": {"tasks": {"merge": "auto"}}})
        with mock.patch.object(self.news, "news_send", lambda addr, text: False):
            self.aset.settings_pass({}, {})
        self.write({"everywhere": {"tasks": {"merge": "auto"}}})
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)
        self.assertIn('name="merge" value="auto"', self.sent[0][1])

    def test_chat_tags_hide_the_message(self):
        """Every line is one <shepherdr-…> tag: the chat shows nothing of it (core/chat-log.js strips Herdr's tags)."""
        rs = self.aset.rows("sp1", {})
        for line in self.aset.notice(rs).split("\n"):
            self.assertRegex(line, r'^<shepherdr-setting name="\w+" value="[^"]*" scope="\w+">[^\n]*</shepherdr-setting>$')

    def test_a_notice_never_ends_work_under_way(self):
        """dmalis/shepherdr#7: a notice can reach an Assistant between its tool calls, and "reply only <hc no-reply/>"
        ended its turn mid-work. Every settings notice ends with the reactions notice's own words (one constant):
        carry on with what you were doing; if nothing, reply only <hc no-reply/>. The template says the same."""
        carry = self.aset.reactions.CARRY_ON
        self.assertIs(self.aset.NOTICE_END, carry)
        self.assertIn("carry on with what you were doing", carry)
        self.assertTrue(carry.endswith("if nothing, reply only <hc no-reply/>."))
        # a change to a running Assistant, and the whole block to one started before
        self.assistant()
        self.aset.session_note("t5")
        self.assistant("t6", "sp2")
        self.write({"everywhere": {"tasks": {"merge": "auto"}}})
        self.aset.settings_pass({}, {})
        self.assertEqual([a for a, _ in self.sent], ["t5", "t6"])
        self.assertTrue(self.sent[1][1].startswith('<shepherdr-setting name="all">'))
        for _, text in self.sent:
            self.assertTrue(text.endswith(f" {carry}</shepherdr-setting>"), text)
            self.assertNotIn("Nothing to answer: reply only", text)  # the old words that ended its turn
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            t = f.read()
        self.assertIn("line tells you one changed (nothing to answer: carry on with what you were doing; if nothing, reply only `<hc no-reply/>`)", t)
        self.assertIn("Nothing to add: carry on with what you were doing; if nothing, reply only `<no-reply>`", t)


class AcceptCommandNews(unittest.TestCase):
    """SHEP-275: a failed "When a task is accepted" command is told to its space's Assistant once, as its
    own line (news.py). A throwaway news file; hc is never run."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.assistant_settings as assistant_settings
        import shepherdr_task.news as news
        import shepherdr_task.reactions as reactions
        self.news, self.mock = news, mock
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store([{"id": 4, "title": "Test databases", "state": "done", "space": "sp1", "merged": True}])
        self.store.loc["folder"] = self.tmp
        self.task = self.store.data["tasks"][0]
        self.sent = []
        for mod, name, value in ((news, "NEWS", os.path.join(self.tmp, "news.json")), (news, "HELD", os.path.join(self.tmp, "held.json")),
                                 (news, "NEWS_SETTLE_MS", -1), (news, "store_files", lambda folder=None: ["/f.json"]),
                                 (news, "read_list", lambda p: {"folder": self.tmp, "tasks": self.store.data["tasks"]}),
                                 (news, "locate", lambda f: self.store.loc), (news, "Store", lambda loc, write=True: self.store),
                                 (news, "coordinator_in", lambda space: "asst-1"), (news, "hc_json", lambda *a: {}),
                                 (news, "news_send", lambda to, text, **k: self.sent.append((to, text)) or True),
                                 (assistant_settings, "settings_pass", lambda *a: None), (reactions, "reactions_pass", lambda *a: None)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_told_once(self):
        self.news.news_pass({})                     # a first look: old news isn't news
        self.task["after_accept"] = {"state": "failed", "code": 3, "tail": "dropdb: database is in use", "log": "/logs/f-4.log"}
        self.news.news_pass({})
        self.assertEqual(len(self.sent), 1)
        self.assertIn('event="accept-failed"', self.sent[0][1])
        self.assertIn('"Test databases" is done, but its "When a task is accepted" command failed: it ended with exit code 3: '
                      'dropdb: database is in use. All its output: /logs/f-4.log', self.sent[0][1].replace("&quot;", '"'))
        self.assertTrue(self.task["after_accept"]["told"])
        self.news.news_pass({})
        self.assertEqual(len(self.sent), 1)

    def test_working_again_after_a_question_or_waited_reply(self):
        for need in ("asks", "reply"):
            with self.subTest(need=need):
                self.sent.clear()
                self.task["state"] = "running"
                current = {"status": "needs", "needs": need, "why": "Which branch?"}
                with self.mock.patch.object(self.news, "live_agents", return_value=[]), self.mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                     self.mock.patch.object(self.news, "news_state", side_effect=lambda *a: (
                         current.copy(), "needs-you" if current["needs"] else None, None)):
                    self.news.news_pass({})
                    current.update(status="working", needs=None, why=None)
                    self.news.news_pass({})
                    self.news.news_pass({})
                resumed = [line for _, line in self.sent if 'event="working-again"' in line]
                self.assertEqual(len(resumed), 1)
                self.assertIn("its earlier question or wait has cleared", resumed[0])


class LateWaitNudge(unittest.TestCase):
    """#883: an Assistant's wait past its Late after nudges its Assistant once, through news_pass and its sends: on the
    first look at a task list too (a wait already late when news first reads it), never again for the same wait, and
    again for a new one. The wait record is as shepherdr-task kept it (its tracking held still)."""
    setUp = AcceptCommandNews.setUp
    V = {"status": "needs", "needs": "reply", "why": "Waiting for Shepherdr's decision"}

    def told(self, passes=1):
        import shepherdr_task.wait_record as wr
        with self.mock.patch.object(self.news, "live_agents", return_value=[]), self.mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                self.mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(self.V)), \
                self.mock.patch.object(wr, "track", lambda *a, **k: (False, None)):
            for _ in range(passes):
                self.news.news_pass({})
        return [line for _, text in self.sent for line in text.split("\n") if 'event="stalled"' in line]

    def wait(self, wid, deadline, gen=1):
        return {"id": wid, "gen": gen, "kind": "reply", "first": 1, "deadline": deadline, "why": "Merge?", "mark": "reply:x"}

    def test_already_late_on_the_first_look_is_told_once(self):
        self.task.update(state="running", merged=False, wait=self.wait("a1b2c3d4e5f60718", 2))
        told = self.told(3)
        self.assertEqual(len(told), 1)
        self.assertIn("is late: its wait is past its Late after time", told[0])

    def test_late_later_is_told_once_per_wait(self):
        from shepherdr_task.base import now
        self.task.update(state="running", merged=False, wait=self.wait("a1b2c3d4e5f60718", now() + 3_600_000))
        self.assertEqual(self.told(2), [])
        self.task["wait"]["deadline"] = 2
        self.assertEqual(len(self.told(2)), 1)
        # a new question (a new wait) late too: told again
        self.task["wait"] = self.wait("0f1e2d3c4b5a6978", 3, gen=2)
        self.assertEqual(len(self.told(2)), 2)
        # handed up, it is the person's: no nudge for it
        self.sent.clear()
        self.task["wait"] = {**self.wait("1111222233334444", 3, gen=3), "up": {"at": 4, "what": "Merge?", "lead": "1111222233334444"}}
        self.assertEqual(self.told(2), [])


class WaitChangesHands(unittest.TestCase):
    """dmalis/shepherdr#114: a wait its Assistant handles, then a prompt only the person may answer, then a stop: each is
    told (its status reads Needs you all along), so the chat's newest row never keeps an older wait's words."""
    setUp = AcceptCommandNews.setUp

    def test_each_hand_is_told_once(self):
        self.news.news_pass({})  # a first look
        self.task.update(state="running", merged=False)
        v = {"status": "working", "needs": None, "why": None}
        events = []
        with self.mock.patch.object(self.news, "live_agents", return_value=[]), self.mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                self.mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                self.mock.patch.object(self.news, "stall_of", lambda *a: None):
            for needs, why in ((None, None), ("reply", "Waits for your reply"), ("reply", "Waits for your reply"),
                               ("asks", "Asks permission"), ("stopped", "Agent stopped")):
                v.update(status="needs" if needs else "working", needs=needs, why=why)
                self.sent.clear()
                self.news.news_pass({})
                events.append([re.search(r'event="([^"]+)"', line).group(1) for _, text in self.sent for line in text.split("\n")])
                if needs == "reply" and self.sent:
                    # the stock reason says "your" to whoever reads it: news of the Assistant's wait says it plainly
                    self.assertIn('is waiting: Waits for a reply · Answer with shepherdr-task answer ', self.sent[0][1])  # Stalls 2d: how to answer it, typed
        self.assertEqual(events, [[], ["waiting"], [], ["needs-you"], ["failed"]])

    def test_a_record_from_before_still_sees_the_hand_change(self):
        # an upgrade's first tick: the saved wait on a reply has no event yet, then a permission prompt comes
        self.news.news_pass({})
        self.task.update(state="running", merged=False)
        v = {"status": "needs", "needs": "reply", "why": "Waits for your reply"}
        with self.mock.patch.object(self.news, "live_agents", return_value=[]), self.mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                self.mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                self.mock.patch.object(self.news, "stall_of", lambda *a: None):
            self.news.news_pass({})
            with open(self.news.NEWS) as f:
                state = json.load(f)
            for rec in state["seen"].values():
                for r in rec.values():
                    if isinstance(r, dict):
                        r.pop("event", None)
            with open(self.news.NEWS, "w") as f:
                json.dump(state, f)
            self.sent.clear()
            v.update(needs="asks", why="Asks permission")
            self.news.news_pass({})
        self.assertEqual(len(self.sent), 1)
        self.assertIn('event="needs-you" needs="asks"', self.sent[0][1])


class HoldStaysQuiet(unittest.TestCase):
    """dmalis/shepherdr#1174, items 3 and 6: a task holding for an outside fix raised a new "waits for a reply" every
    few minutes, then late, as its worker reworded its status; its Assistant settled six by hand. Once settled, a
    reworded status keeps the hold and is told to no one; a new question is told. Through news_pass, its tracking real."""
    setUp = AcceptCommandNews.setUp

    def test_a_settled_hold_reworded_is_no_news_and_a_question_is(self):
        import shepherdr_task.wait_record as wr
        self.news.news_pass({})  # a first look
        self.task.update(state="running", merged=False)
        v = {"status": "needs", "needs": "reply", "why": "Should I hold for the uninstall fix?"}
        told = []
        with self.mock.patch.object(self.news, "live_agents", return_value=[]), self.mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                self.mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                self.mock.patch.object(self.news, "stall_of", lambda *a: None):
            def rest(why):
                v["why"] = why
                self.sent.clear()
                self.news.news_pass({})
                told.append([line for _, text in self.sent for line in text.split("\n") if 'event="waiting"' in line])
            rest("Should I hold for the uninstall fix?")
            wr.settle_answered(self.task["wait"], "settled")   # its Assistant: answer --settled (or --waits-on)
            first = self.task["wait"]["id"]
            rest("Parked: waits on owner")
            rest("Still holding for the uninstall fix")
            self.assertNotEqual(self.task["wait"]["id"], first, "each rewording is a new record")
            self.assertTrue(self.task["wait"]["up"]["settled"], "that keeps the hold")
            rest("The fix is out: rebase now, or keep holding?")
        self.assertEqual([len(x) for x in told], [1, 0, 0, 1])
        self.assertIn("rebase now, or keep holding?", told[-1][0])


class TypedAskOutlivesOtherWaits(unittest.TestCase):
    """feedback 5e26511521: a worker asked its Assistant typed (shepherdr-task ask) while a conflict it had set its status
    line on stood. Its view read Working ("on it"), so no waiting line went out; once that ran out the conflict's wait
    took the task's wait record and only the conflict was told; the Assistant's message about the conflict then ended
    the ask unanswered. An open typed ask is told on its own, told again beside each later wait, never ended by words
    about that wait, and comes back under its id. A throwaway news file; hc is never run."""
    setUp = AcceptCommandNews.setUp

    def begin(self):
        from shepherdr_task.base import now
        import shepherdr_task.wait_record as wr
        self.wr, self.now, self.wrote = wr, now, None
        self.news.news_pass({})  # a first look
        self.task.update(state="running", merged=False, agents=[{"address": "t1", "at": 1}],
                         attention="It conflicts with the base branch.", attention_at=now() - 600_000)
        self.task["ask"] = {"id": "d" * 16, "q": "Keep a tick dequeue?", "at": now() - 60_000,
                            "choices": ["Herdr's merges only", "Keep a tick dequeue"]}
        wr.open_typed(self.task, self.task["ask"])

    def tick(self, **view):
        v = {"status": "working", "needs": None, "why": None, **view}
        wrote = lambda t, at, wait=None, **k: self.wrote is not None and self.wrote > at
        with self.mock.patch.object(self.news, "live_agents", return_value=[]), self.mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                self.mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                self.mock.patch.object(self.news, "stall_of", lambda *a: None), \
                self.mock.patch.object(self.news, "turn_began", lambda t: None), \
                self.mock.patch.object(self.news, "last_question", lambda t: None), \
                self.mock.patch.object(self.news, "written_since", wrote):
            self.sent.clear()
            self.news.news_pass({})
        return [x for _, text in self.sent for x in text.split("\n")]

    def asked(self, lines):
        return [x for x in lines if f'wait="{"d" * 16}" ask="typed"' in x]

    def test_an_ask_is_told_while_its_task_reads_working(self):
        self.begin()
        lines = self.tick()  # the conflict, its worker "on it" by its fresh status line: Working
        [line] = self.asked(lines)
        self.assertIn("is waiting: Keep a tick dequeue? · Choices: Herdr's merges only / Keep a tick dequeue", line.replace("&#x27;", "'"))
        self.assertIn(f'shepherdr-task answer SHEP-4 --wait {"d" * 16}', line)
        self.assertEqual(self.tick(), [], "told once")

    def test_a_fresh_ask_waits_for_its_worker_s_turn_to_end(self):
        self.begin()
        self.task["ask"]["at"] = self.now()
        self.assertEqual(self.tick(), [], "a moment of work after asking: its waiting line comes when it rests")
        lines = self.tick(status="needs", needs="reply", why="Keep a tick dequeue?")
        self.assertEqual(len(self.asked(lines)), 1)
        self.assertEqual(self.tick(status="needs", needs="reply", why="Keep a tick dequeue?"), [], "told once")
        self.task["ask"]["at"] = self.now() - 60_000
        self.assertEqual(self.tick(status="needs", needs="reply", why="Keep a tick dequeue?"), [], "never again on its own")

    def test_a_later_wait_never_hides_or_ends_it(self):
        self.begin()
        self.assertEqual(len(self.asked(self.tick())), 1)
        # the conflict's wait takes the record once its worker is no longer on it: told, with the question again
        lines = self.tick(status="needs", needs="attention", why="It conflicts with the base branch.")
        conflict = [x for x in lines if "conflicts" in x and 'ask="typed"' not in x]
        [again] = self.asked(lines)
        self.assertEqual(len(conflict), 1)
        self.assertIn("Still open, while it also waits on: It conflicts with the base branch.", again)
        t = self.task
        self.assertEqual((t["wait"]["kind"], t["ask"].get("outcome"), bool(t["ask"].get("hidden"))), ("attention", None, True))
        # its Assistant hands it the conflict (a message), it works on it: the ask is back, open, under its id
        self.wrote = self.now() - 1000
        self.tick()  # the conflict's wait is over
        self.assertEqual((t["wait"]["kind"], t["wait"]["outcome"]["how"], t["ask"].get("outcome")), ("attention", "moved-on", None))
        self.tick()
        self.assertEqual((t["wait"]["id"], t["wait"].get("outcome"), t["wait"]["typed"], t["ask"].get("outcome")),
                         ("d" * 16, None, True, None))
        # it rests on its own words: still the ask's wait, told again; never a new words wait
        lines = self.tick(status="needs", needs="reply", why="Main merged; waiting on Assistant")
        self.assertEqual((t["wait"]["id"], t["wait"]["mark"]), ("d" * 16, f"ask:{'d' * 16}"))
        self.assertEqual(len(self.asked(lines)), 1)
        # words written once it is shown again end it, as before
        self.wrote = self.now() + 60_000
        self.tick()
        self.assertEqual(t["ask"]["outcome"]["how"], "moved-on")

    def test_its_line_outlasts_another_word_on_the_same_task(self):
        self.begin()
        self.news.NEWS_SETTLE_MS = 60_000  # nothing goes out yet: the lines wait in the outbox
        self.tick()
        self.tick(status="needs", needs="attention", why="It conflicts with the base branch.")
        self.news.NEWS_SETTLE_MS = -1
        lines = self.tick(status="needs", needs="attention", why="It conflicts with the base branch.")
        self.assertEqual(len(self.asked(lines)), 1, "kept beside the conflict's line, once")
        self.assertEqual(len([x for x in lines if "conflicts" in x and 'ask="typed"' not in x]), 1)

    def test_its_line_waits_for_its_assistant_as_long_as_it_is_open(self):
        self.begin()
        self.news.NEWS_SETTLE_MS = 60_000  # no Assistant takes news for hours
        self.tick()
        with self.mock.patch.object(self.news, "NEWS_KEEP_MS", -1):  # every other line would be too old by now
            self.tick()
        self.news.NEWS_SETTLE_MS = -1
        self.assertEqual(len(self.asked(self.tick())), 1, "still open: still told")

    def test_a_record_from_before_keeps_it_open(self):
        """A store written before this change: the conflict's wait took the record with no ask.hidden. The Assistant's
        message about the conflict, as the conflict ends on the first pass after the update, never ends the ask."""
        self.begin()
        t, ask = self.task, "d" * 16
        t["wait"] = {"id": "e" * 16, "gen": 2, "kind": "attention", "why": "It conflicts with the base branch.",
                     "mark": "attention", "first": self.now() - 30_000, "deadline": self.now() + 60_000,
                     "prev": {"id": ask, "how": "replaced", "at": self.now() - 30_000}}
        self.wrote = self.now() - 1000
        self.tick()
        self.assertEqual((t["wait"]["outcome"]["how"], t["ask"].get("outcome"), bool(t["ask"].get("hidden"))),
                         ("moved-on", None, True))
        self.tick()
        self.assertEqual((t["wait"]["id"], t["wait"].get("outcome"), t["ask"].get("outcome")), (ask, None, None))
        self.tick(status="needs", needs="reply", why="Main merged; waiting on Assistant")
        self.assertEqual((t["wait"]["id"], t["ask"].get("outcome")), (ask, None), "never a new words wait")

    def test_never_told_once_its_task_is_ready_or_stopped(self):
        failing = {"status": "needs", "needs": "attention", "why": "A check fails."}
        for change in ({"state": "ready"}, {"stopped_by": "you"}):
            with self.subTest(change):
                self.setUp()
                self.begin()
                self.news.NEWS_SETTLE_MS = 60_000
                self.tick()  # queued, not sent yet
                self.task.update(change)
                self.news.NEWS_SETTLE_MS = -1
                self.assertEqual(self.asked(self.tick(**failing)), [], "`answer` refuses it now: never told")
                self.assertEqual(self.asked(self.tick(**failing)), [])
                if change.get("state") == "ready":
                    self.assertEqual(self.task["ask"]["outcome"]["how"], "gone", "it never comes back")
                    self.task["state"] = "running"  # back to work on the same check
                    self.assertEqual(self.asked(self.tick(**failing)), [], "never told again")

    def test_a_crash_keeps_it_told(self):
        """A crash or a usage limit (not the person's Stop): `answer` keeps the answer for the task's next agent."""
        self.begin()
        self.tick()
        self.task["stopped_by"] = "error"
        lines = self.tick(status="needs", needs="stopped", why="Its agent crashed.")
        [again] = self.asked(lines)
        self.assertIn("Still open, while it also waits on:", again)

    def test_a_pass_that_never_read_its_task_never_sends_it(self):
        self.begin()
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()  # queued
        self.task["stopped_by"] = "you"
        self.news.NEWS_SETTLE_MS = -1
        with self.mock.patch.object(self.news, "store_files", lambda folder=None: []):
            self.sent.clear()
            self.news.news_pass({}, folder="/elsewhere")  # another folder's pass: this task not read
        self.assertEqual(self.sent, [], "waits for a pass that reads it")
        self.assertEqual(self.asked(self.tick()), [], "that pass finds it stopped by the person: unsaid")

    def test_a_line_queued_before_this_still_goes(self):
        """A news file written before ask marks: its typed line has only its wait id, past every other line's age."""
        import json
        self.begin()
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()  # queued
        with open(self.news.NEWS) as f:
            state = json.load(f)
        [x] = [x for x in state["outbox"] if 'ask="typed"' in x["text"]]
        x.pop("ask")
        x["at"] = 1
        with open(self.news.NEWS, "w") as f:
            json.dump(state, f)
        self.news.NEWS_SETTLE_MS = -1
        lines = self.tick()  # nothing new to tell: only the kept line can go
        self.assertEqual(len(self.asked(lines)), 1, "kept, though older than any other line")
        plain = {"wait": "f" * 16, "text": '<shepherdr-news task="SHEP-4" event="waiting" needs="reply" wait="ffff">It says ask="typed"</shepherdr-news>'}
        self.assertIsNone(self.news.ask_of(plain), "only its opening tag marks a typed line, never its words")


class AskStaysOpenUntilAnswered(unittest.TestCase):
    """dmalis/shepherdr#639: a worker asked its Assistant typed (shepherdr-task ask); Herdr's heads-up that its base moved
    and now conflicts reached it 15 s later, as plain words, and the ask closed as moved-on: no waiting line reached the
    Assistant, and the worker waited 20+ minutes on an answer that never came. The news pass here is the real one, and
    so is what counts as someone writing (agents.written_since over a real Claude Code session log); hc is never run,
    and held lines for the worker are caught."""
    Q = "Rename the flag or keep it?"

    def setUp(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.news as news
        self.real_send = news.news_send  # (before AcceptCommandNews's fake: a test that needs its shell path takes it)
        AcceptCommandNews.setUp(self)

    def begin(self, ago_ms=60_000):
        from shepherdr_task.base import now
        import shepherdr_task.wait_record as wr
        self.wr, self.now, self.held = wr, now, []
        self.log = os.path.join(self.tmp, "session.jsonl")
        open(self.log, "w").close()
        self.news.news_pass({})  # a first look
        self.task.update(state="running", merged=False, agents=[{"address": "t1", "at": 1, "log": self.log}])
        self.task["ask"] = {"id": "d" * 16, "q": self.Q, "at": now() - ago_ms}
        wr.open_typed(self.task, self.task["ask"])

    def write(self, text, ago_ms):
        """One line someone or something pasted into its agent, as Claude Code logs it."""
        import datetime
        import json
        at = datetime.datetime.fromtimestamp((self.now() - ago_ms) / 1000, datetime.timezone.utc)
        with open(self.log, "a") as f:
            f.write(json.dumps({"type": "user", "timestamp": at.isoformat().replace("+00:00", "Z"), "origin": {"kind": "human"},
                                "message": {"role": "user", "content": text}}) + "\n")

    def tick(self, **view):
        v = {"status": "working", "needs": None, "why": None, **view}
        k = {"address": "t1", "foreground": {"name": "claude"}, "labels": {}}
        with self.mock.patch.object(self.news, "live_agents", return_value=[]), \
                self.mock.patch.object(self.news, "task_agents", return_value=([k], [])), \
                self.mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                self.mock.patch.object(self.news, "stall_of", lambda *a: None), \
                self.mock.patch.object(self.news, "turn_began", lambda t: None), \
                self.mock.patch.object(self.news, "last_question", lambda t: None), \
                self.mock.patch.object(self.news, "prompt_answered", lambda *a: None), \
                self.mock.patch.object(self.news, "held_pass", getattr(self, "held_pass", lambda *a, **kw: None)), \
                self.mock.patch.object(self.news, "hold", lambda addr, text, how="send", task=None, **kw:
                                       self.held.append((addr, text, how, task))):
            self.sent.clear()
            self.news.news_pass({})
        return [x for _, text in self.sent for x in text.split("\n")]

    def resting(self):
        return self.tick(status="needs", needs="reply", why=self.Q)

    def heads_ups(self):
        """Herdr's own heads-ups, in their real words: its base moved and now conflicts (heads_up.py), a stacked task's
        base moved (stack.py)."""
        import shepherdr_task.heads_up as heads_up
        import shepherdr_task.stack as stack
        c = {"base": "main", "newest": "abc1234", "sha": "abc1234" + "0" * 33, "by": ["Fix login"], "files": ["a.py"],
             "commits": [("abc1234", "Fix login")], "ref": "origin/main"}
        s = types.SimpleNamespace(name=lambda t: '"Sticker book"')
        t = {"branch": "task/sticker-book", "worktree": "/w"}
        return [heads_up.words(None, t, c),
                stack.words(s, t, {"from": "task/base", "to": "main", "conflict": ["a.py"], "command": "git rebase main"}, "squash"),
                stack.words(s, t, {"from": "task/base", "to": "main", "rebased": True, "command": "git rebase main"})]

    def typed(self, lines):
        return [x for x in lines if f'wait="{"d" * 16}" ask="typed"' in x]

    def closed(self, lines):
        return [x for x in lines if 'event="ask-closed"' in x]

    def test_herdr_s_heads_ups_never_close_an_ask(self):
        self.begin(ago_ms=15_000)  # as SD-474's: the heads-up came seconds after it asked, before it was told
        for i, words in enumerate(self.heads_ups()):
            self.assertTrue(words.startswith("Heads-up from Herdr: "), words)
            self.write(words, 10_000 - i * 1000)  # after it asked
        lines = self.tick() + self.resting()  # its worker read them (a turn), then rests on its question
        t = self.task
        self.assertEqual((t["ask"].get("outcome"), t["wait"]["id"], t["wait"].get("outcome")), (None, "d" * 16, None),
                         "the ask stays open")
        self.assertEqual(len(self.typed(lines)), 1, "its Assistant still gets the question")
        self.assertEqual((self.closed(lines), self.held), ([], []))
        # and shepherdr-task answer still takes it
        self.wr.settle_answered(t["wait"], "answered", self.now())
        self.assertEqual(self.wr.answered(t["wait"])["how"], "answered")

    def test_a_heads_up_beside_someone_s_words_is_still_someone_writing(self):
        from shepherdr_task.agents import someone_wrote
        up = self.heads_ups()[0]
        self.assertFalse(someone_wrote(up, "d" * 16))
        self.assertFalse(someone_wrote(f'<shepherdr-news task="A-1" event="done">x</shepherdr-news>\n{up}', "d" * 16), "a held batch")
        self.assertTrue(someone_wrote(f"{up}\nKeep the old name, says the person", "d" * 16))
        self.assertTrue(someone_wrote(f"Look at this: {up}", "d" * 16), "only a line that starts with it is Herdr's")
        # a restack an Assistant's command made: hc send wraps it as from that terminal
        self.assertFalse(someone_wrote(f'<hc from="t13 shepherdr-handoff-40867">{self.heads_ups()[1]}</hc>', "d" * 16))
        self.assertTrue(someone_wrote('<hc from="t13 shepherdr-handoff-40867">Keep the old name.</hc>', "d" * 16))
        # Herdr's notices about its reviewer or helper
        import shepherdr_task.reviewer_start as reviewer_start
        self.assertFalse(someone_wrote(reviewer_start.moved_on("sd-1-review"), "d" * 16))

    def notices(self):
        """Every plain notice Herdr sends an agent, in its sender's real words."""
        import shepherdr_task.agent_menu as agent_menu
        import shepherdr_task.reviewer_start as reviewer_start
        import shepherdr_task.reviewers as reviewers
        k = {"address": "t7", "name": "sd-1-review", "labels": {"shepherdr.agent": "claude"}, "cwd": "/w"}
        menu = {"id": "m", "cli": "Claude Code", "what": "its permission menu"}
        with self.mock.patch.object(reviewers.shutil, "which", lambda *a: None):
            return (self.heads_ups() + [reviewers.message(k, why, "boom", False) for why in ("error", "blank", "screen", "frozen")]
                    + [reviewer_start.message(k, why, "Trust this folder?") for why in ("startup", "screen")]
                    + [reviewer_start.moved_on("sd-1-review"), agent_menu.note("sd-1-review", menu),
                       agent_menu.note("SD-1's helper", menu, findings=False)])

    def test_herdr_s_plain_notices_start_with_its_opener(self):
        """Every builder of a plain notice to an agent is marked at its sender (@ask_closed.notice), so someone_wrote()
        knows exactly the lines it built as Herdr's own: a new plain notice needs the same mark, or it closes an open ask."""
        import shepherdr_task.agent_menu as agent_menu
        import shepherdr_task.heads_up as heads_up
        import shepherdr_task.reviewer_start as reviewer_start
        import shepherdr_task.reviewers as reviewers
        import shepherdr_task.stack as stack
        from shepherdr_task.agents import someone_wrote
        for fn in (heads_up.words, stack.words, reviewers.message, reviewer_start.message, reviewer_start.moved_on, agent_menu.note):
            self.assertTrue(hasattr(fn, "__wrapped__"), fn.__name__)
        words = self.notices()
        self.assertEqual(len(words), 12)
        import shepherdr_task.ask_closed as ask_closed
        for w in words:
            self.assertFalse(someone_wrote(w, "d" * 16), w)
            self.assertFalse(someone_wrote(f'<hc from="t13 shepherdr-handoff-40867">{w}</hc>', "d" * 16), w)
            # one held unmarked at the upgrade is marked by its first words
            self.assertTrue(ask_closed.LEGACY.match(ask_closed.MARKED.match(w).group(1)), w)

    def test_a_reply_that_starts_like_herdr_is_someone_writing(self):
        """Only Herdr's own notices, by their senders' first words: someone's reply that starts "Herdr: " (or names
        Herdr's heads-up mid-line) still closes the ask."""
        from shepherdr_task.agents import someone_wrote
        up, begun = self.heads_ups()[0], self.notices()[9]  # (built: marked as Herdr's own)
        self.assertTrue(begun.startswith("Herdr: your reviewer sd-1-review has begun now"), begun)
        for w in ("Herdr: use the existing held-news path.", "Herdr: your call, keep the old name.",
                  "Herdr: your reviewer is fine, go on.", "Herdr waits on you: keep it.", "About the Heads-up from Herdr: ignore it.",
                  "Herdr: your reviewer sd-1-review has begun now, so keep the old name and continue.",  # the review's case
                  up.split(". ")[0] + ". Keep the old name.", begun + " Keep the old name."):
            self.assertTrue(someone_wrote(w, "d" * 16), w)
            self.assertTrue(someone_wrote(f'<hc from="t9 assistant">{w}</hc>', "d" * 16), w)
        self.begin()
        self.write('<hc from="t9 assistant">Herdr: use the existing held-news path.</hc>', 30_000)
        lines = self.tick() + self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on")
        self.assertEqual(len(self.closed(lines)), 1)

    def terminals(self, **labels):
        """hc get's answer for each address: {address: labels}."""
        import shepherdr_task.base as base
        return self.mock.patch.object(base, "hc_json", lambda *a: {"address": a[1], "state": "live", "labels": labels[a[1]]}
                                      if a[:1] == ("get",) and a[1] in labels else None)

    def test_its_own_assistants_chat_reply_answers_it(self):
        """#833, layer 9 (Feedback 58: f653d48a01, f30fc65563, d7b2220428): the asked Assistant answered by a plain
        message to its worker, and the ask closed 'without an answer', both told so long after the work went on. A
        message from the task's own Assistant's terminal while its ask is open is that ask's answer: answered by chat,
        its words kept, and nobody told it closed unanswered."""
        self.begin()
        self.write('<hc from="t9 assistant">Keep the old name.</hc>', 30_000)  # a plain reply, not shepherdr-task answer
        with self.terminals(t9={"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}):
            lines = self.tick() + self.tick()
        a = self.task["ask"]
        self.assertEqual((a["outcome"]["how"], a["outcome"]["by"], a["outcome"]["from"]), ("answered", "chat", "t9"))
        self.assertEqual(self.closed(lines), [], "its Assistant isn't told it closed unanswered")
        self.assertEqual([h for h in self.held if "closed without an answer" in h[1]], [], "nor its worker")
        self.assertNotIn("ask_closed", self.task)
        from shepherdr_task.ask_wait import answer_of
        self.assertEqual(answer_of(self.task, "d" * 16), "Keep the old name.")

    def test_its_own_assistants_reply_in_hcs_full_wrapper_answers_it(self):
        """Review round 1: hc's wrapper may carry more attributes after from (reach=…); the reply still answers it."""
        self.begin()
        self.write('<hc from="t9 assistant" reach="hc send t9 when done or stuck">Keep the old name.</hc>', 30_000)
        with self.terminals(t9={"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}):
            self.tick()
            self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "answered")
        from shepherdr_task.ask_wait import answer_of
        self.assertEqual(answer_of(self.task, "d" * 16), "Keep the old name.")

    def test_another_machines_assistant_never_answers_it(self):
        """Review round 1: a reply from another machine's terminal whose space has the same id closes it as before."""
        self.begin()
        self.write('<hc from="far/t9 assistant">Keep the old name.</hc>', 30_000)
        with self.terminals(**{"far/t9": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}}):
            lines = self.tick() + self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on")
        self.assertEqual(len(self.closed(lines)), 1)

    def test_an_assistant_reply_closes_it_and_both_are_told(self):
        """Another space's Assistant (or any terminal that isn't the task's own Assistant) writing still closes it
        unanswered, both told (#639)."""
        self.begin()
        self.write('<hc from="t9 assistant">Keep the old name.</hc>', 30_000)  # a plain reply, not shepherdr-task answer
        with self.terminals(t9={"shepherdr.role": "coordinator", "shepherdr.space": "other"}):
            lines = self.tick() + self.tick()
        t = self.task
        self.assertEqual(t["ask"]["outcome"]["how"], "moved-on")
        self.assertEqual(self.typed(lines), [])
        [line] = self.closed(lines)
        self.assertIn(f'task="SHEP-4" event="ask-closed" wait="{"d" * 16}"', line)
        self.assertIn(f"question closed without an answer (a message reached its worker after it asked): {self.Q}", line)
        [(addr, text, how, task)] = self.held
        self.assertEqual((addr, how), ("t1", "news"), "held for its next rest, never into a turn")
        self.assertIn("Your question to your Assistant closed without an answer: a message reached you after you asked", text)
        self.assertIn(self.Q, text)
        self.assertTrue(text.startswith('<shepherdr-news task="SHEP-4" event="ask-closed"'), "tagged: no one writing")

    def test_an_ask_closed_another_way_is_told_once(self):
        """Something else that counts as someone writing (here, a line from another terminal) closes it unanswered:
        its worker hears why and its Assistant gets the question, once; nothing else is said."""
        self.begin()
        self.tick()
        self.tick()
        self.assertEqual(self.task["ask"].get("outcome"), None)
        self.write("Can you also look at the login page?", 20_000)
        lines = self.tick() + self.tick() + self.tick()
        self.assertEqual(len(self.closed(lines)), 1)
        self.assertEqual(len(self.held), 1)
        self.assertNotIn("ask_closed", self.task, "told: nothing left to tell")

    def test_a_newer_question_tells_the_assistant_of_the_one_it_replaced(self):
        """asks.cmd_ask replaces an open ask (TypedAsks.test_a_second_ask_says_it_replaced_the_first runs it): its
        Assistant hears the old question closed; its worker heard it from its own ask, so nothing is held for it."""
        import shepherdr_task.ask_closed as ask_closed
        self.begin(ago_ms=5_000)
        self.tick()
        old = self.task["ask"]
        ask_closed.closed(self.task, old, "replaced", self.now())   # another question: no `by` (asks.cmd_ask)
        self.task["ask"] = {"id": "e" * 16, "q": "Keep it?", "at": self.now()}
        self.wr.open_typed(self.task, self.task["ask"])
        lines = self.tick() + self.tick(status="needs", needs="reply", why="Keep it?")
        [line] = self.closed(lines)
        self.assertIn(f'wait="{"d" * 16}"', line)
        self.assertIn(f"question closed without an answer (its worker asked a newer question): {self.Q}", line)
        self.assertNotIn("Its newer question (wait", line, "another question: nothing says to carry the old one's answer")
        self.assertTrue([x for x in lines if f'wait="{"e" * 16}" ask="typed"' in x], "the new one as its own line")
        self.assertEqual(self.held, [])

    def test_a_newer_question_the_same_says_where_an_answer_to_the_old_one_goes(self):
        """dmalis/shepherdr#1174, item 9: its Assistant's work for the old question still runs: when the newer one asks
        exactly the same (asks.cmd_ask keeps it as `by`), its line says an answer by the old id goes there."""
        import shepherdr_task.ask_closed as ask_closed
        self.begin(ago_ms=5_000)
        self.tick()
        ask_closed.closed(self.task, self.task["ask"], "replaced", self.now(), by="e" * 16)
        self.task["ask"] = {"id": "e" * 16, "q": self.Q, "at": self.now()}
        self.wr.open_typed(self.task, self.task["ask"])
        [line] = self.closed(self.tick() + self.resting())
        self.assertIn(f"Its newer question (wait {'e' * 16}) asks exactly the same and comes as its own line: your "
                      "answer to this one by its id goes there.", line)

    def outbox(self):
        import json
        with open(self.news.NEWS) as f:
            return [x for x in json.load(f).get("outbox") or [] if x["event"] == "ask-closed"]

    def test_its_assistant_s_line_waits_until_an_assistant_takes_it(self):
        """The notice stays on its task until an Assistant took its line: an outbox line lost or too old is made again,
        and a news state whose save failed only means it is told again."""
        import json
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        self.news.NEWS_SETTLE_MS = 60_000  # no Assistant takes news for a while
        self.tick()
        self.tick()
        self.assertEqual(len(self.task["ask_closed"]), 1, "kept on its task until told")
        self.assertEqual(len(self.outbox()), 1, "one line, never one per pass")
        with open(self.news.NEWS) as f:
            state = json.load(f)
        for x in state["outbox"]:
            x["at"] = 0  # too old: an outbox line goes after ask_closed.KEEP_MS
        with open(self.news.NEWS, "w") as f:
            json.dump(state, f)
        self.tick()
        self.assertEqual(self.outbox(), [], "the old line went")
        self.tick()
        self.assertEqual(len(self.outbox()), 1, "made again from its task")
        state["outbox"] = []  # its news state lost the line (a failed save)
        with open(self.news.NEWS, "w") as f:
            json.dump(state, f)
        self.tick()
        self.assertEqual(len(self.outbox()), 1, "made again from its task")
        with open(self.news.NEWS) as f:
            before = f.read()
        self.news.NEWS_SETTLE_MS = -1
        self.assertEqual(len(self.closed(self.tick())), 1, "told once an Assistant takes news")
        with open(self.news.NEWS, "w") as f:
            f.write(before)  # the save after that send failed
        self.assertEqual(len(self.closed(self.tick())), 1, "told again: a duplicate is cheap, a lost question isn't")
        self.assertEqual(self.closed(self.tick()), [])
        self.assertNotIn("ask_closed", self.task, "an Assistant took it: the notice is done")
        self.assertEqual(self.closed(self.tick()), [])
        self.assertEqual(len(self.held), 1, "its worker told once")
        with open(self.news.NEWS) as f:
            self.assertEqual(json.load(f).get("ask_closed_told"), {}, "its told mark goes with it")

    def test_an_assistant_that_exited_gets_it_once_it_is_back(self):
        """An Assistant whose agent exited (a plain shell in front): its other news is held as before, but the closed
        question waits in the outbox for an agent, never in the six-hour held queue."""
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        shell = {"state": "live", "foreground": {"name": "zsh"}}
        agent = {"state": "live", "foreground": {"name": "claude"}, "labels": {"shepherdr.agent": "claude"}}
        with self.mock.patch.object(self.news, "hc_json", lambda *a: shell if a[:1] == ("get",) else {}):
            self.assertEqual(self.closed(self.tick() + self.tick()), [])
        self.assertEqual(len(self.outbox()), 1)
        self.assertIn("ask_closed", self.task)
        with self.mock.patch.object(self.news, "hc_json", lambda *a: agent if a[:1] == ("get",) else {}):
            self.assertEqual(len(self.closed(self.tick())), 1)
            self.tick()
        self.assertNotIn("ask_closed", self.task)

    def test_a_replaced_question_survives_a_failed_news_save(self):
        """The review's case: a newer ask closed the first, and the news state's save failed after the task list's."""
        import shepherdr_task.ask_closed as ask_closed
        self.begin(ago_ms=5_000)
        self.tick()
        with open(self.news.NEWS) as f:
            before = f.read()
        ask_closed.closed(self.task, self.task["ask"], "replaced", self.now(), by="e" * 16)
        self.task["ask"] = {"id": "e" * 16, "q": "Keep it?", "at": self.now()}
        self.wr.open_typed(self.task, self.task["ask"])
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()
        with open(self.news.NEWS, "w") as f:
            f.write(before)
        self.news.NEWS_SETTLE_MS = -1
        lines = self.tick() + self.tick()
        self.assertEqual(len([x for x in self.closed(lines) if f'wait="{"d" * 16}"' in x]), 1)

    def test_a_question_closed_as_its_task_ends_is_still_told(self):
        """A notice left on a task that ended since (its list read, not written, otherwise) is told all the same."""
        import shepherdr_task.ask_closed as ask_closed
        self.begin()
        self.tick()
        ask_closed.closed(self.task, self.task["ask"], "moved-on", self.now())
        self.task.update(state="done", merged=True)
        self.wr.settle_answered(self.task["wait"], "gone", self.now())
        self.assertEqual(len(self.closed(self.tick() + self.tick())), 1)

    def test_an_archived_task_s_question_is_still_told(self):
        """The review's case: archived before an Assistant took the line, and that line then too old for the outbox."""
        import json
        import shepherdr_task.ask_closed as ask_closed
        self.begin()
        self.tick()
        ask_closed.closed(self.task, self.task["ask"], "moved-on", self.now())
        self.task.update(state="done", merged=True, archived=True)
        self.wr.settle_answered(self.task["wait"], "gone", self.now())
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()
        with open(self.news.NEWS) as f:
            state = json.load(f)
        for x in state["outbox"]:
            x["at"] = 0
        with open(self.news.NEWS, "w") as f:
            json.dump(state, f)
        self.tick()
        self.news.NEWS_SETTLE_MS = -1
        self.assertEqual(len(self.closed(self.tick() + self.tick())), 1)
        self.tick()
        self.assertNotIn("ask_closed", self.task)

    def test_a_send_that_was_only_held_is_no_delivery(self):
        """The review's case: hc get saw the Assistant's agent, news_send's own look a shell, so it went to the held
        queue ("held"): the notice stays on its task, and its line goes again once delivered."""
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        got = ["held"]
        with self.mock.patch.object(self.news, "news_send", lambda to, text, **k: self.sent.append((to, text)) or got[0]):
            self.assertEqual(len(self.closed(self.tick())), 1)
            self.assertIn("ask_closed", self.task, "held, not delivered")
            self.tick()
            got[0] = True
            self.assertEqual(len(self.closed(self.tick())), 1, "told again, now delivered")
            self.tick()
        self.assertNotIn("ask_closed", self.task)

    def test_notices_built_at_once_never_close_an_ask(self):
        """The review's case: a reviewer notice and a restack notice built at the same time (in two processes, in
        life), then delivered: each carries its own mark, so there is nothing shared for one to undo. The ask stays open
        and its Assistant gets it by its wait id."""
        import threading
        import shepherdr_task.reviewer_start as reviewer_start
        import shepherdr_task.stack as stack
        s = types.SimpleNamespace(name=lambda t: '"Base"')
        made = {}

        def build(i):
            made[i] = (reviewer_start.moved_on("sd-1-review") if i % 2 else
                       stack.words(s, {"branch": f"task/b{i}"}, {"from": "task/base", "to": "main", "rebased": True, "command": "x"}))
        threads = [threading.Thread(target=build, args=(i,)) for i in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.begin(ago_ms=15_000)
        self.write(made[1], 10_000)  # the reviewer notice
        self.write(f'<hc from="t13 shepherdr-handoff-40867">{made[0]}</hc>', 9_000)  # the restack, from an Assistant's command
        lines = self.tick() + self.resting()
        self.assertEqual((self.task["ask"].get("outcome"), self.task["wait"]["id"]), (None, "d" * 16), "the ask stays open")
        self.assertEqual(len(self.typed(lines)), 1, "its Assistant gets the question by its wait id")
        self.assertEqual(self.closed(lines), [])

    def before_the_upgrade(self, *items):
        """The held queue as #639 found it: items ((text, how, more)) held, unmarked, and no upgrade done yet (#639's
        own flag, its done mark, not there either)."""
        from shepherdr_task.base import STORE, now
        flag = os.path.join(STORE, ".shepherdr-notices-marked-2")  # (#653 names its own)
        for f in (flag, os.path.join(STORE, ".shepherdr-notices-marked")):
            if os.path.exists(f):
                os.remove(f)  # as before the upgrade
        self.addCleanup(lambda: open(flag, "w").close())
        os.makedirs(STORE, exist_ok=True)
        with open(self.news.HELD, "w") as f:
            json.dump({"t1": [{"text": text, "how": how, "at": now(), **more} for text, how, more in items]}, f)
        return flag

    def old_heads_up(self):
        """A heads-up (its base moved and now conflicts) as heads_up.py built it before #639 marked them."""
        import shepherdr_task.heads_up as heads_up
        c = {"base": "main", "newest": "abc1234", "sha": "abc1234" + "0" * 33, "by": ["Fix login"], "files": ["a.py"],
             "commits": [("abc1234", "Fix login")], "ref": "origin/main"}
        return heads_up.words.__wrapped__(None, {"branch": "task/old-held", "worktree": "/w"}, c)

    def test_a_notice_held_before_the_upgrade_never_closes_an_ask(self):
        """The review's case: a heads-up built before #639 marked them, still in the held queue at the upgrade, is
        delivered after: the first open of the held queue marks it by its first words, so the ask stays open and its
        Assistant gets it by its wait id. #653: only an entry Herdr's own news path held (news_send held it as news): a
        line someone else had held then, or one held since, is not marked."""
        from shepherdr_task.agents import someone_wrote
        from shepherdr_task.base import now
        old = self.old_heads_up()
        mine = "Herdr: use the held-news path for this one."
        self.before_the_upgrade((old, "news", {}), (mine, "send", {}))
        with self.news.held_messages() as held:  # the first open after the upgrade (held_pass, before it sends)
            delivered = held["t1"][0]["text"]
            self.assertEqual(held["t1"][1]["text"], mine)
        self.assertTrue(delivered.startswith(old) and delivered != old, delivered)
        self.assertTrue(someone_wrote(mine, "d" * 16))
        self.begin(ago_ms=15_000)
        self.write(delivered, 10_000)  # then held_pass delivers it as held
        lines = self.tick() + self.resting()
        self.assertEqual((self.task["ask"].get("outcome"), self.task["wait"]["id"]), (None, "d" * 16), "the ask stays open")
        self.assertEqual(len(self.typed(lines)), 1, "its Assistant gets the question by its wait id")
        self.assertEqual(self.closed(lines), [])
        later = old + " Again."  # held after the upgrade, never built by a marked builder
        with self.news.held_messages() as held:
            held.setdefault("t1", []).append({"text": later, "how": "news", "at": now()})
        with self.news.held_messages() as held:
            self.assertEqual(held["t1"][-1]["text"], later, "once only: never a line held since")
        self.assertTrue(someone_wrote(later, "d" * 16))

    def test_the_upgrade_is_done_only_once_its_queue_is_saved(self):
        """#653, gap 1: the upgrade recorded itself done before the held queue it marked was saved. Here every save of
        the queue fails during its first open, while a delivery is tried from it: the next open still marks the old
        heads-up, so what goes then never closes the ask. Done again, it changes nothing."""
        old = self.old_heads_up()
        flag = self.before_the_upgrade((old, "news", {}))
        real = os.replace

        def replace(a, b):
            if b == self.news.HELD:
                raise OSError("disk full")
            return real(a, b)
        with self.mock.patch.object(self.news.os, "replace", replace), self.assertRaises(OSError):
            with self.news.held_messages() as held:  # held_pass's open: it tries to deliver, its agent is busy
                self.assertNotEqual(held["t1"][0]["text"], old, "marked before anything is taken from it")
        self.assertFalse(os.path.exists(flag), "a failed save leaves it to do")
        with self.news.held_messages() as held:
            delivered = held["t1"][0]["text"]
        self.assertTrue(os.path.exists(flag))
        with self.news.held_messages() as held:
            self.assertEqual(held["t1"][0]["text"], delivered, "done again (or after), it changes nothing")
        self.begin(ago_ms=15_000)
        self.write(delivered, 10_000)
        lines = self.tick() + self.resting()
        self.assertEqual(self.task["ask"].get("outcome"), None, "the ask stays open")
        self.assertEqual((len(self.typed(lines)), self.closed(lines)), (1, []))

    def test_a_held_reply_that_starts_like_herdr_is_never_marked(self):
        """#653, gap 2: the upgrade marked any held line that began as Herdr's notices did, so an Assistant's reply held
        for its worker ("Heads-up from Herdr: …", plain words) read as Herdr's and never closed the ask. Only an entry
        Herdr's news path held is marked; a reply, held as "send" or from a page, stays the words someone wrote."""
        from shepherdr_task.agents import someone_wrote
        reply = "Heads-up from Herdr: ignore it, keep the old name."
        self.before_the_upgrade((reply, "send", {}), (reply, "news", {"mark": "p1"}),
                                (f'<shepherdr-assistant from="mac">x\n{reply}</shepherdr-assistant>', "news", {}))
        with self.news.held_messages() as held:
            texts = [x["text"] for x in held["t1"]]
        self.assertEqual(texts[:2], [reply, reply])
        self.assertNotIn("shepherdr-notice", texts[2])
        self.begin()
        self.write(texts[0], 30_000)
        self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on")
        self.assertTrue(someone_wrote(reply, "d" * 16))

    def test_a_copy_of_herdr_s_notice_is_someone_writing(self):
        """#653, gap 2: a mark counted by its look, so an exact copy of one of Herdr's notices (an Assistant pasting it
        back to its worker) read as Herdr's own. Its first delivery is Herdr's; a copy after it is someone writing."""
        up = self.heads_ups()[0]
        self.begin(ago_ms=15_000)
        self.write(up, 12_000)
        self.tick()
        self.assertEqual(self.task["ask"].get("outcome"), None, "Herdr's own delivery leaves it open")
        self.write(f'<hc from="t9 assistant">{up}</hc>', 8_000)  # the same line, word for word, from its Assistant
        lines = self.tick() + self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on")
        self.assertEqual(len(self.closed(lines)), 1)
        from shepherdr_task.agents import someone_wrote
        self.assertTrue(someone_wrote(f"{up}\n{up}", "d" * 16), "twice in one message: the second is a copy")
        import shepherdr_task.ask_closed as ask_closed
        m = ask_closed.MARKED.match(up)
        made = f"{m.group(1)} {ask_closed.MARK.format(m.group(2), 'f' * 8 + '0' * 8)}"  # an id the record never had
        self.assertFalse(someone_wrote(made, "d" * 16), "unknown (its write may have failed): the ask stays open")

    def test_a_marked_line_with_no_record_leaves_the_ask_open(self):
        """#653: with no record to go by (none, or unreadable), a marked line alone never closes an ask: an answer, or
        a reply of someone's, still does."""
        import shepherdr_task.ask_closed as ask_closed
        from shepherdr_task.agents import someone_wrote
        up = self.heads_ups()[0]
        gone = os.path.join(self.tmp, "no-record.json")
        for broken in (False, True):
            if broken:
                with open(gone, "w") as f:
                    f.write("{not json")
            with self.mock.patch.object(ask_closed, "_record_path", lambda: gone):
                self.assertFalse(someone_wrote(up, "d" * 16))
                self.assertTrue(someone_wrote(f"{up}\nKeep the old name.", "d" * 16), "a reply beside it still counts")
                self.assertTrue(someone_wrote(f'<shepherdr-answer task="SHEP-4" wait="{"d" * 16}">Keep it.</shepherdr-answer>\n{up}',
                                              "d" * 16), "and an answer")
        with self.mock.patch.object(ask_closed, "_record_path", lambda: gone):
            self.begin(ago_ms=15_000)
            self.write(up, 10_000)
            lines = self.tick() + self.resting()
        self.assertEqual(self.task["ask"].get("outcome"), None, "the ask stays open")
        self.assertEqual(len(self.typed(lines)), 1)

    def test_the_record_is_bounded_and_says_what_it_dropped(self):
        """The record keeps RECORD_MAX ids and RECORD_KEEP_MS at most; an id it may have dropped is unknown (the ask
        stays open), never someone writing; it survives a restart (it is a file in Herdr's store)."""
        import shepherdr_task.ask_closed as ask_closed
        from shepherdr_task.agents import someone_wrote
        path = os.path.join(self.tmp, "record.json")
        with self.mock.patch.object(ask_closed, "_record_path", lambda: path), \
                self.mock.patch.object(ask_closed, "RECORD_MAX", 3):
            first = ask_closed.marked("Herdr: one")
            for i in range(4):
                ask_closed.marked(f"Herdr: more {i}")
            with open(path) as f:
                rec = json.load(f)
            self.assertEqual(len(rec["n"]), 3)
            self.assertNotIn(ask_closed.MARKED.match(first).group(3), rec["n"])
            self.assertFalse(someone_wrote(first, "d" * 16), "dropped: unknown, so the ask stays open")
            ask_closed._read[0] = None  # as a new process reads it
            self.assertFalse(someone_wrote(ask_closed.marked("Herdr: newest"), "d" * 16))

    def test_the_whole_resume_prompt_is_marked(self):
        """#653, gap 3: a worker that starts again with what came while it was stopped got them under an introduction
        of Herdr's that carried no mark, after the carry-on nudge, so its open ask closed though every kept notice was
        marked. The whole first message is Herdr's: its nudge, the introduction, each kept notice."""
        from cmdspace import commands
        import shepherdr_task.review_records as review_records
        self.begin(ago_ms=15_000)
        self.news.hold("t1", self.heads_ups()[0], "news", task=self.store.key(self.task))
        got = {}
        with self.mock.patch.object(commands, "live_agents", lambda key: []), \
                self.mock.patch.object(commands, "_start_again", lambda s, t, space, key, argv_json, message, parent, nudge, by=None:
                                       got.update(message=message) or t["agents"].append({"address": "t2", "at": 2, "log": self.log})
                                       or ({"address": "t2"}, True)):  # (as the real one adds its agent)
            commands.start_again(self.store, self.task, "sp1", nudge=commands.SWITCH_NUDGE)
        self.assertIn(self.news.KEPT_INTRO, got["message"])
        self.assertIn(commands.SWITCH_NUDGE, got["message"])
        # the reviewer-status notice _start_again puts after it: a round still running when its worker restarted
        row = {"name": "sd-1-review", "address": "t7", "round": 1, "sha": "a" * 40}
        with self.mock.patch.object(review_records, "on", lambda t: True), \
                self.mock.patch.object(review_records, "running", lambda t, design=False: None if design else row), \
                self.mock.patch.object(review_records, "hc_json", lambda *a: {"state": "live"}):
            held = review_records.still_running_words(self.store, self.task)
        self.assertIn("Your reviewer sd-1-review is still at work on review round 1", held)
        self.write("\n\n".join([got["message"], held]), 10_000)  # its resumed session's first message, whole
        lines = self.tick() + self.resting()
        self.assertEqual(self.task["ask"].get("outcome"), None, "the ask stays open")
        self.assertEqual((len(self.typed(lines)), self.closed(lines)), (1, []))
        # and cmd_resume's own carry-on nudge
        import contextlib
        from shepherdr_task.agents import someone_wrote
        with self.mock.patch.object(commands, "start_again", lambda *a, **k: got.update(k) or ({"address": "t2"}, True)), \
                self.mock.patch.object(commands, "live_agents", lambda key: []), \
                self.mock.patch.object(commands, "open_store", lambda args: contextlib.nullcontext(self.store)), \
                self.mock.patch.object(commands, "view", lambda s, t: {}), self.mock.patch.object(commands, "say", lambda *a: None):
            commands.cmd_resume(types.SimpleNamespace(id="4", space="sp1", agent=None, argv=None, parent=None))
        self.assertIn(commands.RESUME_NUDGE, got["message"])
        self.assertFalse(someone_wrote(got["message"], "d" * 16))

    def exits_between(self, restarted):
        """The Assistant's terminal shows its agent at news_pass's look, a plain shell at news_send's own: its restart
        (restarted: the new address, or None when it fails) takes the batch."""
        calls = []
        agent = {"state": "live", "foreground": {"name": "claude"}, "labels": {"shepherdr.agent": "claude"}}
        shell = {"state": "live", "address": "asst-1", "foreground": {"name": "zsh"}, "labels": {"shepherdr.role": "coordinator"}}

        def get(*a):
            if a[:1] != ("get",):
                return {}
            calls.append(a)
            return agent if len(calls) == 1 else shell
        import shepherdr_task.revive as revive
        with self.mock.patch.object(self.news, "hc_json", get), \
                self.mock.patch.object(self.news, "news_send", self.real_send), \
                self.mock.patch.object(revive, "restart_assistant", lambda k, text: self.sent.append(("asst-2", text)) or restarted):
            return self.tick()

    def test_an_assistant_restarted_with_it_is_told_once(self):
        """#653, gap 4: the Assistant exited between the two looks and started again with the closed question in its
        first message: that was reported as held, so the notice stayed on its task and was told again later."""
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        self.news.NEWS_SETTLE_MS = 60_000  # its line queued, not yet sent
        self.tick()
        self.news.NEWS_SETTLE_MS = -1
        lines = self.exits_between("asst-2")
        self.assertEqual(len(self.closed(lines)), 1, "in its restart's first message")
        lines = self.tick() + self.tick()
        self.assertEqual(self.closed(lines), [], "never again")
        self.assertNotIn("ask_closed", self.task)
        self.assertEqual(self.outbox(), [])

    def test_a_failed_restart_leaves_it_in_the_outbox_only(self):
        """dmalis/shepherdr#646: its restart failed, so the batch went to the held queue while the notice stayed on its
        task: once its Assistant was back, both sent it. Now only the outbox keeps it, and it is told once."""
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()
        self.news.NEWS_SETTLE_MS = -1
        self.held.clear()
        self.exits_between(None)
        self.assertEqual([h for h in self.held if 'event="ask-closed"' in h[1]], [], "never into the held queue")
        self.assertEqual(len(self.outbox()), 1, "kept in the outbox")
        self.assertIn("ask_closed", self.task)
        lines = self.tick() + self.tick()
        self.assertEqual(len(self.closed(lines)), 1, "told once its Assistant is back")
        self.assertNotIn("ask_closed", self.task)

    def test_a_failed_upgrade_save_delivers_nothing(self):
        """Round 1's review: the upgrade's save failed, and the queue was handed on anyway: held_pass delivered from a
        queue whose marks weren't on disk. Now the open itself fails: nothing is delivered until a retry saves it."""
        old = self.old_heads_up()
        self.before_the_upgrade((old, "news", {}))
        real, looked, opened = os.replace, [], []

        def replace(a, b):
            if b == self.news.HELD:
                raise OSError("disk full")
            return real(a, b)
        with self.mock.patch.object(self.news.os, "replace", replace), \
                self.mock.patch.object(self.news, "hc_json", lambda *a: looked.append(a) or {}):
            with self.assertRaises(OSError):
                self.news.held_pass({})
            with self.assertRaises(OSError):
                with self.news.held_messages() as held:
                    opened.append(held)
        self.assertEqual((looked, opened), ([], []), "its sender never reached")
        with open(self.news.HELD) as f:
            self.assertEqual(json.load(f)["t1"][0]["text"], old, "the queue on disk as it was")
        with self.news.held_messages() as held:  # the retry
            self.assertIn("shepherdr-notice", held["t1"][0]["text"])

    def test_an_upgrade_from_639_as_installed(self):
        """Round 1's review: #639 as installed could leave its done flag beside a queue it never saved, and it marked a
        reply by its words. #653's upgrade has its own flag: an old heads-up Herdr queued is marked still, and a #639
        mark gets an id only on an entry Herdr queued (round 2: when it was held is no evidence). One on a reply held
        before (#639 marked it by its words), or on a copy held since as "send" or from a page, goes."""
        import shepherdr_task.ask_closed as ask_closed
        from shepherdr_task.agents import someone_wrote
        from shepherdr_task.base import STORE, now
        old = self.old_heads_up()
        reply = "Heads-up from Herdr: keep the old name."
        built = "Herdr: your reviewer sd-1-review has begun now."
        mark = lambda w: f'{w} <shepherdr-notice h="{ask_closed._hash(w)}"/>'
        self.before_the_upgrade((old, "news", {}), (mark(reply), "send", {"at": now() - 120_000}),
                                (mark(built), "news", {}), (mark(built), "send", {"mark": "p1"}), (mark(built), "send", {}))
        old_flag = os.path.join(STORE, ".shepherdr-notices-marked")
        open(old_flag, "w").close()  # #639's: done, though its queue never saved
        os.utime(old_flag, (now() / 1000 - 60, now() / 1000 - 60))
        with self.news.held_messages() as held:
            texts = [x["text"] for x in held["t1"]]
        self.assertTrue(texts[0].startswith(old) and ask_closed.ids(texts[0]), texts[0])
        self.assertEqual(texts[1], reply, "a reply's #639 mark goes")
        self.assertTrue(texts[2].startswith(built) and ask_closed.ids(texts[2]), texts[2])
        self.assertEqual(texts[3:], [built, built], "a copy held as send or from a page: someone writing")
        self.assertTrue(os.path.exists(os.path.join(STORE, ".shepherdr-notices-marked-2")))
        self.assertTrue(someone_wrote(texts[1], "d" * 16))
        self.begin(ago_ms=15_000)
        self.write(texts[0], 12_000)
        self.write(texts[2], 10_000)
        lines = self.tick() + self.resting()
        self.assertEqual((self.task["ask"].get("outcome"), len(self.typed(lines))), (None, 1), "the ask stays open")
        self.write(texts[1], 5_000)
        self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on", "the reply closes it")

    def test_a_copy_past_the_log_tail_or_in_another_log_is_someone_writing(self):
        """Round 1's review: the first carrier in the 128 KB log tail counted as Herdr's, so a copy after a large tool
        result, or in another agent's session, read as Herdr's own. A notice is bound to its delivery, the first log
        line that carries it; a #639 mark (no id) logged after the record began is someone writing too."""
        import datetime
        up = self.heads_ups()[0]
        self.begin(ago_ms=15_000)
        self.write(up, 12_000)
        at = datetime.datetime.fromtimestamp((self.now() - 11_000) / 1000, datetime.timezone.utc)
        with open(self.log, "a") as f:  # a tool's 140 KB output: the original falls out of the tail
            f.write(json.dumps({"type": "assistant", "timestamp": at.isoformat().replace("+00:00", "Z"),
                                "message": {"role": "assistant", "content": [{"type": "text", "text": "x" * 140_000}]}}) + "\n")
        self.write(f'<hc from="t9 assistant">{up}</hc>', 8_000)
        self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on", "past the tail: a copy")

    def test_a_copy_into_another_session_is_someone_writing(self):
        """The same, in another agent's session: its own delivery there first, then a copy into this one. A #639 mark
        (no id) logged after the record began is someone writing too."""
        import shepherdr_task.ask_closed as ask_closed
        from shepherdr_task.agents import someone_wrote, written_since
        self.begin(ago_ms=15_000)
        other = ask_closed.marked("Herdr: your reviewer sd-1-review has begun now.")
        log2 = os.path.join(self.tmp, "other.jsonl")
        keep = self.log
        self.log = log2
        self.write(other, 9_000)
        self.log = keep
        self.assertFalse(written_since({"agents": [{"log": log2}]}, self.now() - 60_000), "Herdr's own, there")
        self.write(other, 5_000)
        self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on", "a copy into another session")
        words = "Heads-up from Herdr: keep the old name."
        old = f'{words} <shepherdr-notice h="{ask_closed._hash(words)}"/>'
        since = ask_closed._record()["since"]
        self.assertTrue(someone_wrote(old, "d" * 16, (), (log2, since)), "a #639 mark made after the record began")
        self.assertFalse(someone_wrote(old, "d" * 16, (), (log2, since - 1)), "one logged before it: #639's own")

    def test_a_failed_record_write_leaves_the_ask_open(self):
        """Round 1's review: the record write failed and the notice went anyway, read as someone writing: the genuine
        heads-up closed the ask. An id the record doesn't have is unknown: the ask stays open."""
        import shepherdr_task.ask_closed as ask_closed
        self.heads_ups()  # a readable record from earlier, begun ten minutes ago
        with open(ask_closed._record_path()) as f:
            rec = json.load(f)
        from shepherdr_task.base import now
        rec.update(since=now() - 600_000, floor=now() - 600_000)  # (floor: round 1's name for it)
        with open(ask_closed._record_path(), "w") as f:
            json.dump(rec, f)
        real = os.replace

        def replace(a, b):
            if b == ask_closed._record_path():
                raise OSError("disk full")
            return real(a, b)
        with self.mock.patch.object(ask_closed.os, "replace", replace):
            up = self.heads_ups()[0]
        self.assertNotIn(ask_closed.MARKED.match(up).group(3), ask_closed._record()["n"])
        self.begin(ago_ms=15_000)
        self.write(up, 10_000)
        lines = self.tick() + self.resting()
        self.assertEqual(self.task["ask"].get("outcome"), None, "the ask stays open")
        self.assertEqual((len(self.typed(lines)), self.closed(lines)), (1, []))

    def test_a_restart_then_a_failed_held_pass_tells_once(self):
        """Round 1's review: the Assistant restarted with its closed question, and the held pass after it failed: the
        outbox's ack was never saved, so the next tick told it again. It is saved before the held pass."""
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()
        self.news.NEWS_SETTLE_MS = -1

        def broken(*a, **kw):
            raise OSError("disk full")
        self.held_pass = broken
        with self.assertRaises(OSError):
            self.exits_between("asst-2")
        self.assertEqual(sum('event="ask-closed"' in t for _, t in self.sent), 1, "in its restart's first message")
        del self.held_pass
        lines = self.tick() + self.tick()
        self.assertEqual(self.closed(lines), [], "never again")
        self.assertNotIn("ask_closed", self.task)

    def told(self, *waits):
        """The news state's TOLD as a pass saved it: an Assistant took these waits' lines from the outbox."""
        from shepherdr_task.base import now
        import shepherdr_task.ask_closed as ask_closed
        with open(self.news.NEWS, "w") as f:
            json.dump({ask_closed.TOLD: {f"f#4|{w}": now() for w in waits}}, f)

    def test_a_line_held_before_646_is_never_told_twice(self):
        """Round 1's review: a queue saved before #646's fix holds a closed question's line for an Assistant whose
        restart failed, while the outbox keeps it too. The final check: the upgrade dropped it even when it was the
        only copy left. Now it stays until its Assistant took that line from the outbox (held_pass does that first);
        its worker's own line, held for its task, stays."""
        import shepherdr_task.ask_closed as ask_closed
        line = '<shepherdr-news task="#4" event="ask-closed" wait="dddd">Its question closed without an answer</shepherdr-news>'
        worker = line.replace("#4", "SHEP-4")
        items = ((line, "news", {}), (f"{line}\nHerdr: also this.", "news", {}), (worker, "news", {"task": "SHEP-4"}))
        self.before_the_upgrade(*items)
        with self.news.held_messages() as held:
            self.assertEqual([x["text"] for x in held["t1"]], [x[0] for x in items], "perhaps its only copy: kept")
            ask_closed.drop_told(held)
            self.assertEqual(len(held["t1"]), 3, "not told yet: kept")
        self.told("dddd")
        with self.news.held_messages() as held:
            ask_closed.drop_told(held)
            self.assertEqual([x["text"] for x in held["t1"]], ["Herdr: also this.", worker], "told: never twice")
        calls = []
        with self.mock.patch.object(ask_closed, "drop_told", lambda h: calls.append(1)), \
                self.mock.patch.object(self.news, "hc_json", lambda *a: {}):
            self.news.held_pass({})
        self.assertEqual(calls, [1], "held_pass does it first")

    def test_a_held_message_that_quotes_a_closed_line_is_kept(self):
        """Round 2's review: the #646 cleanup removed any line carrying an ask-closed tag, so a person's held message
        quoting one lost it, and an entry of only that went. Only Herdr's own held news line, whole, goes."""
        import shepherdr_task.ask_closed as ask_closed
        line = '<shepherdr-news task="#4" event="ask-closed" wait="dddd">Its question closed without an answer</shepherdr-news>'
        mine = f"Please look at this notice\n{line}"
        self.before_the_upgrade((mine, "news", {"mark": "p1"}), (mine, "send", {}), (line, "send", {}),
                                (f"{line} and this", "news", {}), (line, "news", {}))
        self.told("dddd")
        with self.news.held_messages() as held:
            ask_closed.drop_told(held)
            texts = [x["text"] for x in held["t1"]]
        self.assertEqual(texts, [mine, mine, line, f"{line} and this"])

    def test_a_copy_read_before_its_delivery_is_still_someone_writing(self):
        """Round 2's review: the notice was bound to whichever log was read first, so a copy in another worker's
        session, read before the real delivery, took its place. A notice is for the agent Herdr sent it to (sent_to)."""
        import shepherdr_task.ask_closed as ask_closed
        from shepherdr_task.agents import written_since
        self.begin(ago_ms=15_000)
        other = ask_closed.marked("Herdr: your reviewer sd-1-review has begun now.")
        getattr(ask_closed, "sent_to", lambda *a: None)(other, "w-a")  # Herdr's send, to another task's worker
        self.write(f'<hc from="t9 assistant">{other}</hc>', 5_000)  # its Assistant's copy, here
        self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on", "read first, still a copy")
        log2 = os.path.join(self.tmp, "other.jsonl")
        keep, self.log = self.log, log2
        self.write(other, 9_000)
        self.log = keep
        self.assertFalse(written_since({"agents": [{"address": "w-a", "log": log2}]}, self.now() - 60_000),
                         "Herdr's own, at its agent")

    def test_a_restart_then_a_failed_save_tells_once(self):
        """Round 2's review: the Assistant restarted with its closed question and the save that marked it told failed,
        so the next tick told it again. Its session already carries it: told, not sent again."""
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()
        self.news.NEWS_SETTLE_MS = -1
        real, calls = self.news._save_news, []

        def save(state):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("disk full")
            return real(state)
        with self.mock.patch.object(self.news, "_save_news", save), self.assertRaises(OSError):
            self.exits_between("asst-2")
        first = [t for _, t in self.sent if 'event="ask-closed"' in t]
        self.assertEqual(len(first), 1, "in its restart's first message")
        asst = os.path.join(self.tmp, "assistant.jsonl")
        keep, self.log = self.log, asst
        self.write(first[0], 2_000)  # its new session logs its first message
        import datetime
        at = datetime.datetime.fromtimestamp((self.now() - 1_000) / 1000, datetime.timezone.utc)
        with open(asst, "a") as f:  # then a 270 KB tool result: its first message is far out of any tail
            f.write(json.dumps({"type": "assistant", "timestamp": at.isoformat().replace("+00:00", "Z"),
                                "message": {"role": "assistant", "content": [{"type": "text", "text": "x" * 270_000}]}}) + "\n")
        self.log = keep
        k = {"state": "live", "foreground": {"name": "claude"}, "labels": {"shepherdr.resume": json.dumps({"log": asst})}}
        with self.mock.patch.object(self.news, "hc_json", lambda *a: k if a[:1] == ("get",) else {}):
            lines = self.tick() + self.tick()
        self.assertEqual(self.closed(lines), [], "never again")
        self.assertNotIn("ask_closed", self.task)
        self.assertEqual(self.outbox(), [])

    def test_a_worker_s_line_in_its_assistant_s_session_tells_nothing(self):
        """The final check: the worker's own line for a closed question shares its wait id, so one forwarded into its
        Assistant's session retired the Assistant's line unsent. Only the Assistant's very line counts as told."""
        import shepherdr_task.ask_closed as ask_closed
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()
        self.news.NEWS_SETTLE_MS = -1
        n = self.task["ask_closed"][0]
        asst = os.path.join(self.tmp, "assistant.jsonl")
        keep, self.log = self.log, asst
        self.write(f'<hc from="t1 worker">{ask_closed.worker_line("SHEP-4", n)}</hc>', 1_000)
        self.log = keep
        k = {"state": "live", "foreground": {"name": "claude"}, "labels": {"shepherdr.resume": json.dumps({"log": asst})}}
        with self.mock.patch.object(self.news, "hc_json", lambda *a: k if a[:1] == ("get",) else {}):
            lines = self.tick()
        self.assertEqual(len(self.closed(lines)), 1, "its Assistant's own line goes")

    def test_a_copy_kept_for_a_stopped_worker_is_someone_writing(self):
        """The final check: a copy held for a stopped worker (a page's reply) gave its next agent the notice's place
        when it started with what was kept. Only a notice that was for the terminal it was held for moves on."""
        import shepherdr_task.ask_closed as ask_closed
        from cmdspace import commands
        self.begin(ago_ms=15_000)
        other = ask_closed.marked("Herdr: your reviewer sd-1-review has begun now.")
        ask_closed.sent_to(other, "w-a")  # Herdr's own send, to another task's worker
        self.news.hold("t1", other, "send", task=self.store.key(self.task), mark="p1")  # the copy, from a page
        got = {}
        with self.mock.patch.object(commands, "live_agents", lambda key: []), \
                self.mock.patch.object(commands, "_start_again", lambda s, t, space, key, argv_json, message, parent, nudge, by=None:
                                       got.update(message=message) or t["agents"].append({"address": "t2", "at": 2, "log": self.log})
                                       or ({"address": "t2"}, True)):  # (a resume: its session goes on)
            commands.start_again(self.store, self.task, "sp1", nudge=commands.RESUME_NUDGE)
        self.assertIn(other, got["message"])
        self.assertEqual(ask_closed._record()["n"][ask_closed.MARKED.match(other).group(3)]["to"], ["w-a"])
        self.write(got["message"], 10_000)
        self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on", "the copy is someone writing")

    def test_a_copy_between_two_agents_of_one_task_is_someone_writing(self):
        """The final check: any of a task's agents counted as the notice's own, so a copy from one agent's session into
        another's read as Herdr's. Only the agents of the session log it was sent to count: a session moved on to
        another terminal (a resume, a carry-over) keeps its notices."""
        import shepherdr_task.ask_closed as ask_closed
        self.begin(ago_ms=15_000)
        up = ask_closed.marked("Herdr: your reviewer sd-1-review has begun now.")
        ask_closed.sent_to(up, "t1")
        self.write(up, 12_000)
        self.task["agents"].append({"address": "t9", "at": 3, "log": self.log})  # the same session, carried over
        lines = self.tick() + self.resting()
        self.assertEqual((self.task["ask"].get("outcome"), len(self.typed(lines))), (None, 1), "its own session")
        log0 = os.path.join(self.tmp, "earlier.jsonl")
        mine = ask_closed.marked("Herdr: your reviewer sd-1-review has begun now.")
        ask_closed.sent_to(mine, "t0")  # to its earlier agent
        self.task["agents"].insert(0, {"address": "t0", "at": 0, "log": log0})
        self.write(f'<hc from="t9 assistant">{mine}</hc>', 5_000)  # a copy, in the newer session
        self.tick()
        self.assertEqual(self.task["ask"]["outcome"]["how"], "moved-on")

    def test_an_urgent_mark_never_queues_it_twice(self):
        """urgent.first() rewrites a queued line's tag in place: the outbox keeps one line per closed question."""
        import json
        import shepherdr_task.urgent as urgent
        self.begin()
        self.write("Can you also look at the login page?", 20_000)
        self.news.NEWS_SETTLE_MS = 60_000
        self.tick()
        with open(self.news.NEWS) as f:
            state = json.load(f)
        for x in state["outbox"]:
            x["text"] = urgent.tagged(x["text"], True)
        with open(self.news.NEWS, "w") as f:
            json.dump(state, f)
        for _ in range(4):
            self.tick()
        self.assertEqual(len(self.outbox()), 1)
        self.assertIn('urgent="yes"', self.outbox()[0]["text"])

    def test_an_ask_closed_before_this_is_never_told(self):
        self.begin()
        self.task["ask"]["outcome"] = {"how": "moved-on", "at": self.now() - 1000}  # a record from before #639
        self.task["wait"]["outcome"] = {"how": "moved-on", "at": self.now() - 1000}
        self.assertEqual(self.closed(self.tick() + self.tick()), [])
        self.assertEqual(self.held, [])

    def test_a_task_that_ends_or_is_answered_says_nothing_more(self):
        self.begin()
        self.wr.settle_answered(self.task["wait"], "answered", self.now() - 10_000)
        self.task["ask"]["outcome"] = {"how": "answered", "at": self.now() - 10_000}
        self.write(f'<shepherdr-answer task="SHEP-4" wait="{"d" * 16}">Keep it.</shepherdr-answer>', 5_000)
        self.tick()
        self.assertEqual(self.closed(self.tick()), [])
        self.setUp()
        self.begin()
        self.task["state"] = "ready"
        self.assertEqual(self.closed(self.tick(status="ready") + self.tick(status="ready")), [])
        self.assertNotIn("ask_closed", self.task, "ready ends it with nothing more said")
        self.assertEqual(self.held, [])


class TildeNewsGoesToEverything(AcceptCommandNews):
    """3.2.8: this computer's own ~ space sits beside Everything in the home folder. A task in it is told to Everything,
    which keeps every task's news, once; never to the ~ space's own Assistant too. Throwaway files; hc is never run."""

    def setUp(self):
        from unittest import mock
        super().setUp()
        import shepherdr_task.launch as launch
        self.launch = launch
        here = [{"id": "home", "folder": launch.HOME}, {"id": "tilde", "folder": launch.HOME + "/"}, {"id": "sp1", "folder": "/srv/shop"}]
        for name, value in (("core_spaces", lambda: here), ("coordinator_in", lambda space: f"asst-{space}")):
            p = mock.patch.object(self.news, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_told_once(self):
        pass  # the parent's case, run there

    def test_which_is_which(self):
        H = self.launch.HOME
        self.assertEqual((self.launch.everything_of([{"id": "tilde", "folder": H}, {"id": "home", "folder": H}]),
                          self.launch.tilde_of([{"id": "tilde", "folder": H}, {"id": "home", "folder": H}])), ("home", "tilde"))
        self.assertEqual(self.launch.tilde_of([{"id": "home", "folder": H}, {"id": "sp9", "folder": "/srv"}]), None)
        self.assertEqual(self.launch.everything_of([{"id": "spz", "folder": H}, {"id": "spa", "folder": H}]), "spa")

    def test_a_task_in_tilde_is_told_to_everything(self):
        self.task["space"] = "tilde"
        self.news.news_pass({})
        self.task["after_accept"] = {"state": "failed", "code": 3, "tail": "x", "log": "/logs/f-4.log"}
        self.news.news_pass({})
        self.assertEqual([to for to, _ in self.sent], ["asst-home"])
        self.news.news_pass({})
        self.assertEqual(len(self.sent), 1, "told once")

    def test_another_space_keeps_its_own(self):
        self.news.news_pass({})
        self.task["after_accept"] = {"state": "failed", "code": 3, "tail": "x", "log": "/logs/f-4.log"}
        self.news.news_pass({})
        self.assertEqual([to for to, _ in self.sent], ["asst-sp1"])


class Urgent(unittest.TestCase):
    """dmalis/shepherdr#119 (docs/specs/urgent-tasks.md, slice 1): a task the person marks urgent. The real CLI on a
    throwaway store with a fake hc for the mark, its refusals and what show and list say; news and the settings note
    in-process with hc faked, as AcceptCommandNews and AssistantSettings do."""

    # ---- the real CLI ------------------------------------------------------------------------

    def cli_setup(self):
        import shutil
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "hc"), "w") as f:
            f.write(URGENT_HC)
        os.chmod(os.path.join(self.bin, "hc"), 0o755)
        self.store = os.path.join(self.tmp, "store")
        self.folder, self.other = os.path.join(self.tmp, "shop"), os.path.join(self.tmp, "blog")
        os.makedirs(self.folder)
        os.makedirs(self.other)
        self.env = {"HOME": os.environ["HOME"], "PATH": f"{self.bin}:/usr/bin:/bin", "HC_SESSION": "urgent-t", "SHEPHERDR_SESSION": "urgent-t",
                    "SHEPHERDR_TASK_STORE": self.store, "SHEPHERDR_TASK_SETTINGS": os.path.join(self.tmp, "settings.json"),
                    "SHEPHERDR_NO_MIGRATE": "1", "TMPDIR": self.tmp,
                    # on this run's throwaway HOME, hc on the throwaway session (this fake) goes through, its runtime folder its own (#479)
                    "SHEPHERDR_TASK_THROWAWAY": "1", "XDG_RUNTIME_DIR": self.tmp}

    def ht(self, *args, env=None, ok=True):
        p = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), *args], capture_output=True, text=True,
                           env={**self.env, **(env or {})}, cwd=self.folder, timeout=60)
        if ok:
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        return p

    def tasks(self, folder=None):
        out = []
        for name in os.listdir(self.store) if os.path.isdir(self.store) else []:
            if name.endswith(".json") and not name.startswith("."):
                with open(os.path.join(self.store, name)) as f:
                    d = json.load(f)
                if isinstance(d, dict) and os.path.realpath(d.get("folder") or "") == os.path.realpath(folder or self.folder):
                    out += d["tasks"]
        return out

    def listed(self, folder=None):
        return {t["title"]: t for t in json.loads(self.ht("list", "--json", "--folder", folder or self.folder).stdout)["tasks"]}

    def hc_calls(self):
        try:
            with open(os.path.join(self.bin, "calls.log")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def test_mark_unmark_show_and_list(self):
        self.cli_setup()
        self.ht("add", "Fix checkout", "--here", "--space", "sp1", "--urgent")
        self.ht("add", "Tidy footer", "--here", "--space", "sp1")
        [fix, tidy] = self.tasks()
        self.assertIsInstance(fix["urgent"], int)
        self.assertNotIn("urgent", tidy)
        first = fix["urgent"]
        rows = self.listed()
        self.assertIs(rows["Fix checkout"]["urgent"], True)  # true, never the raw time
        self.assertNotIn("urgent", rows["Tidy footer"])
        self.assertIn("\nUrgent: yes\n", self.ht("show", "1").stdout)
        self.assertNotIn("Urgent:", self.ht("show", "2").stdout)
        self.assertIs(json.loads(self.ht("show", "1", "--json").stdout)["urgent"], True)
        # marked again: the first time stays; a second task marked by edit
        self.ht("edit", "1", "--urgent")
        self.ht("edit", "2", "--urgent", "on")
        self.assertEqual(self.tasks()[0]["urgent"], first)
        self.assertIs(self.listed()["Tidy footer"]["urgent"], True)
        # unmarked
        self.ht("edit", "1", "--urgent", "off")
        self.assertNotIn("urgent", self.tasks()[0])
        self.assertNotIn("urgent", self.listed()["Fix checkout"])
        self.assertNotIn("Urgent:", self.ht("show", "1").stdout)
        self.assertNotIn(["send"], [c[:1] for c in self.hc_calls()])  # marking sends nothing to anyone

    def test_done_by_any_path_ends_it_and_reopening_never_brings_it_back(self):
        self.cli_setup()
        self.ht("add", "Fix checkout", "--here", "--space", "sp1", "--urgent")
        self.ht("done", "1")
        self.assertNotIn("urgent", self.listed()["Fix checkout"])
        p = self.ht("edit", "1", "--urgent", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('"Fix checkout" is done: only an open task can be urgent.', p.stderr)
        self.ht("reopen", "1")
        self.assertEqual(self.tasks()[0]["state"], "todo")
        self.assertNotIn("urgent", self.listed()["Fix checkout"])  # done after it was marked: still not urgent
        self.assertIn("urgent", self.tasks()[0])  # the old time is kept, and changes nothing
        self.ht("edit", "1", "--urgent")  # marked again: a new time, after its done
        t = self.tasks()[0]
        self.assertGreater(t["urgent"], t["done_at"])
        self.assertIs(self.listed()["Fix checkout"]["urgent"], True)
        # archived: refused, and an archived one is never urgent
        self.ht("archive", "1")
        self.assertNotIn("urgent", json.loads(self.ht("show", "1", "--json").stdout))
        p = self.ht("edit", "1", "--urgent", ok=False)
        self.assertIn('"Fix checkout" is archived: only an open task can be urgent.', p.stderr)
        self.ht("edit", "1", "--urgent", "off")  # unmarking always goes
        self.assertNotIn("urgent", self.tasks()[0])

    def test_a_refused_mark_moves_nothing_and_a_good_one_moves_with_it(self):
        self.cli_setup()
        self.ht("add", "Fix checkout", "--here", "--space", "sp1")
        self.ht("archive", "1")
        p = self.ht("edit", "1", "--urgent", "--space", "sp2", "--move-to", self.other, ok=False)
        self.assertIn("is archived: only an open task can be urgent", p.stderr)
        self.assertEqual([t["title"] for t in self.tasks()], ["Fix checkout"])
        self.assertEqual(self.tasks(self.other), [])
        self.ht("unarchive", "1")
        self.ht("edit", "1", "--urgent", "--space", "sp2", "--move-to", self.other)
        self.assertEqual(self.tasks(), [])
        self.assertIs(self.listed(self.other)["Fix checkout"]["urgent"], True)

    def test_a_tasks_own_agent_is_refused_before_anything_is_sent(self):
        self.cli_setup()
        self.ht("add", "Fix checkout", "--here", "--space", "sp1")
        worker = {"SHEPHERDR_BROWSER_TASK": "shop#1"}
        n = len(self.hc_calls())
        for args in (["add", "Another", "--here", "--space", "sp1", "--urgent"], ["edit", "1", "--urgent"], ["edit", "1", "--urgent", "off"],
                     ["edit", "1", "--urg"], ["edit", "1", "--urgent=on"], ["--on", "vm-a", "edit", "SHOP-3", "--urgent"],
                     ["--detach", "edit", "1", "--urgent"], ["--detach", "--on", "vm-a", "add", "X", "--urgent"]):
            with self.subTest(args=args):
                p = self.ht(*args, env=worker, ok=False)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(p.stderr.strip(), "shepherdr-task: Only the person marks a task urgent.")
        p = self.ht("edit", "1", "--urgent", "--json", env=worker, ok=False)
        self.assertEqual(json.loads(p.stdout), {"error": "Only the person marks a task urgent."})
        self.assertEqual(len(self.hc_calls()), n)  # nothing went to vm-a, nothing ran as a job
        self.assertEqual(len(self.tasks()), 1)
        self.assertNotIn("urgent", self.tasks()[0])
        # a reviewer or helper: no SHEPHERDR_BROWSER_TASK, but its terminal is labelled with its task
        with open(os.path.join(self.bin, "terminals.json"), "w") as f:
            json.dump({"t9": {"address": "t9", "state": "live", "labels": {"shepherdr.task": "shop#1", "shepherdr.role": "reviewer"}},
                       "t5": {"address": "t5", "state": "live", "labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}}}, f)
        p = self.ht("--on", "vm-a", "edit", "SHOP-1", "--urgent", env={"HC_TERMINAL_ID": "t9"}, ok=False)
        self.assertEqual(p.stderr.strip(), "shepherdr-task: Only the person marks a task urgent.")
        self.assertEqual([c[0] for c in self.hc_calls()[n:]], ["get"])
        # the same agent's other edits go as before; Shepherdr's own chat marks it
        self.ht("edit", "1", "--title", "Fix the checkout", env=worker)
        self.ht("edit", "1", "--urgent", env={"HC_TERMINAL_ID": "t5"})
        # after a bare --, --urgent is a word (a title), not the flag
        self.ht("add", "--here", "--space", "sp1", "--", "--urgent", env=worker)
        self.assertNotIn("urgent", self.listed()["--urgent"])
        self.assertIs(self.listed()["Fix the checkout"]["urgent"], True)

    def test_the_rule(self):
        """urgent_now: the one reader shepherdr-task has (slice 2's web/shared/urgent.ts isUrgent takes the same cases)."""
        sys.path.insert(0, BIN)
        from shepherdr_task.urgent import urgent_now
        cases = [({}, False), ({"state": "todo"}, False), ({"state": "todo", "urgent": 5}, True),
                 *[({"state": st, "urgent": 5}, True) for st in ("scheduled", "queued", "running", "ready")],
                 ({"state": "done", "urgent": 5}, False), ({"state": "todo", "urgent": 5, "archived": 9}, False),
                 ({"state": "running", "urgent": 5, "done_at": 7}, False),   # done after it was marked: reopen, resume, switch, a reply
                 ({"state": "running", "urgent": 9, "done_at": 7}, True),    # marked again after
                 ({"state": "ready", "urgent": 5, "done_at": 5}, False),
                 ({"state": "todo", "urgent": True}, False), ({"state": "todo", "urgent": "5"}, False), ({"state": "todo", "urgent": 0}, False),
                 ({"state": "todo", "urgent": None}, False), ({"state": "migrated", "urgent": 5}, False)]
        for t, want in cases:
            self.assertIs(urgent_now(t), want, t)

    def test_pins(self):
        """What the mark relies on in shepherdr-task: if one of these changes, adapt the patch (fork-patch skill, step 4)."""
        import inspect
        sys.path.insert(0, BIN)
        from shepherdr_task import assistant_settings, browsers, news
        # the variable a task's worker shell carries (the agent check reads it)
        from cmdspace import commands
        # the variable a task's worker shell carries (the agent check reads it)
        self.assertEqual(browsers.browser_env("shop#1", "sp1")[0], "SHEPHERDR_BROWSER_TASK=shop#1")
        # edit: the mark's check, then the move, then the store for the other changes
        src = inspect.getsource(commands.cmd_edit)
        self.assertLess(src.index("urgent.check_before_move(args)"), src.index("move_task(args)"))
        self.assertLess(src.index("move_task(args)"), src.index("with open_store(args) as s"))
        # nothing that reopens a task forgets when it was done (the rule reads done_at)
        pkg = os.path.join(BIN, "shepherdr_task")
        for name in os.listdir(pkg):
            if name.endswith(".py"):
                with open(os.path.join(pkg, name)) as f:
                    body = f.read()
                self.assertNotRegex(body, r'pop\(\s*"done_at"', name)
                self.assertNotRegex(body, r'for k in \([^)]*"done_at"', name)
        # settings_pass tells a running chat a changed row by its label's digest, and the row's check sits before the send
        src = inspect.getsource(assistant_settings.settings_pass)
        for part in ("had = parse(labels.get(LABEL))", "now_digest = parse(digest(rs))", "if had == now_digest:",
                     "changed = [r for r in rs if had.get(r[\"key\"]) != now_digest[r[\"key\"]]]"):
            self.assertIn(part, src)
        self.assertLess(src.index("urgent.for_running(changed, k)"), src.index("news_send(addr, text)"))
        # news_line's tag: task and event first, the wait's kind, then the mark
        store = Store([{"id": 4, "title": "Fix checkout", "state": "running", "space": "sp1", "urgent": 5}])
        t = store.data["tasks"][0]
        v = {"status": "needs", "needs": "reply", "why": "Which plan?"}
        self.assertRegex(news.news_line(store, t, v, "waiting"),
                         r'^<shepherdr-news task="SHEP-4" event="waiting" needs="reply" urgent="yes">"Fix checkout" is waiting: [^<]*</shepherdr-news>$')
        t.pop("urgent")
        self.assertRegex(news.news_line(store, t, v, "waiting"), r'^<shepherdr-news task="SHEP-4" event="waiting" needs="reply">')

    # ---- news ----------------------------------------------------------------------------------

    def news_setup(self, k=None):
        AcceptCommandNews.setUp(self)
        import shepherdr_task.urgent as urgent
        self.store.data["tasks"] = [{"id": 4, "title": "Tidy footer", "state": "running", "space": "sp1"},
                                    {"id": 5, "title": "Fix checkout", "state": "running", "space": "sp1"}]
        self.status = {4: "working", 5: "working"}
        self.labelled = []
        # by default a running chat told what urgent means already (its label has the row)
        self.k = k or self.k_of(settings=f"review:aaaaaa,{urgent.KEY}:{urgent._hash()}")
        for mod, name, value in ((self.news, "live_agents", lambda key: []), (self.news, "task_agents", lambda key: ([], [])), (self.news, "stall_of", lambda *a: None),
                                 (self.news, "view", lambda s, t, live=None, helpers=(): {"status": self.status[t["id"]], "needs": None, "why": None}),
                                 (self.news, "hc_json", lambda *a: self.k if a[:2] == ("get", "asst-1") else {}),
                                 (urgent, "run", lambda argv, **kw: self.labelled.append(argv))):
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.news.news_pass({})  # a first look

    def nth(self, n):
        return next(t for t in self.store.data["tasks"] if t["id"] == n)

    def test_news_of_an_urgent_task_says_so_and_comes_first(self):
        self.news_setup()
        self.nth(5)["urgent"] = 1
        self.status.update({4: "ready", 5: "ready"})
        self.news.news_pass({})
        self.assertEqual(len(self.sent), 1)
        lines = self.sent[0][1].split("\n")
        self.assertEqual(lines, ['<shepherdr-news task="SHEP-5" event="ready" urgent="yes">"Fix checkout" is ready</shepherdr-news>',
                                 '<shepherdr-news task="SHEP-4" event="ready">"Tidy footer" is ready</shepherdr-news>'])
        # several urgent: first among themselves, in their usual order
        self.sent.clear()
        self.nth(4)["urgent"] = 1
        self.nth(5).pop("urgent")
        self.store.data["tasks"].append({"id": 6, "title": "Sort images", "state": "running", "space": "sp1", "urgent": 1})
        self.status.update({4: "working", 5: "working", 6: "working"})
        self.news.news_pass({})
        self.status.update({4: "ready", 5: "ready", 6: "ready"})
        self.news.news_pass({})
        self.assertEqual([re.search(r'task="([^"]+)"', x).group(1) for x in self.sent[-1][1].split("\n")], ["SHEP-4", "SHEP-6", "SHEP-5"])

    def test_the_mark_is_read_again_when_the_message_goes(self):
        self.news_setup()
        with self.mock.patch.object(self.news, "NEWS_SETTLE_MS", 10 ** 9):
            self.nth(4)["urgent"] = 1
            self.status.update({4: "ready", 5: "ready"})
            self.news.news_pass({})  # queued: 4 marked, 5 not
            self.assertEqual(self.sent, [])
        # before it goes: 4 unmarked, 5 marked
        self.nth(4).pop("urgent")
        self.nth(5)["urgent"] = 1
        self.news.news_pass({})
        self.assertEqual(self.sent[0][1].split("\n"), ['<shepherdr-news task="SHEP-5" event="ready" urgent="yes">"Fix checkout" is ready</shepherdr-news>',
                                                       '<shepherdr-news task="SHEP-4" event="ready">"Tidy footer" is ready</shepherdr-news>'])

    def test_a_folder_scoped_pass_keeps_what_was_noted_for_other_lists(self):
        self.news_setup()
        with open(self.news.NEWS) as f:
            st = json.load(f)
        # queued earlier from another folder's list, urgent then; this pass doesn't read that list
        st["outbox"] = [{"key": "blog#2", "space": "sp1", "folder": "blog", "event": "ready", "status": "ready", "stall": None,
                         "text": '<shepherdr-news task="BLOG-2" event="ready" urgent="yes">"Draft post" is ready</shepherdr-news>', "at": int(time.time() * 1000) - 10000, "urgent": True}]
        with open(self.news.NEWS, "w") as f:
            json.dump(st, f)
        self.status[5] = "ready"
        self.news.news_pass({}, folder=self.tmp)
        self.assertEqual(self.sent[0][1].split("\n"), ['<shepherdr-news task="BLOG-2" event="ready" urgent="yes">"Draft post" is ready</shepherdr-news>',
                                                       '<shepherdr-news task="SHEP-5" event="ready">"Fix checkout" is ready</shepherdr-news>'])

    def k_of(self, fg="claude", settings="review:aaaaaa,merge:bbbbbb"):
        labels = {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}
        if settings is not None:
            labels["shepherdr.settings"] = settings
        return {"address": "asst-1", "state": "live", "turn": 3, "foreground": {"name": fg}, "labels": labels}

    def test_the_first_urgent_line_to_a_chat_not_told_yet_leads_with_what_it_means(self):
        self.news_setup(self.k_of())
        import shepherdr_task.urgent as urgent
        self.nth(5)["urgent"] = 1
        self.status[5] = "ready"
        self.news.news_pass({})
        lines = self.sent[0][1].split("\n")
        import shepherdr_task.assistant_settings as aset
        self.assertEqual(lines[0], f'<shepherdr-setting name="urgent" value="on" scope="everywhere">{urgent.NOTICE} {aset.NOTICE_END}</shepherdr-setting>')
        self.assertTrue(lines[0].startswith('<shepherdr-setting name="urgent" value="on" scope="everywhere">New in Shepherdr: Urgent tasks: '))
        self.assertTrue(lines[0].endswith(" if nothing, reply only <hc no-reply/>.</shepherdr-setting>"))
        self.assertEqual(lines[1:], ['<shepherdr-news task="SHEP-5" event="ready" urgent="yes">"Fix checkout" is ready</shepherdr-news>'])
        # its label has the row now, the rest as it was (settings_pass still tells what else changed)
        [label] = self.labelled
        self.assertEqual(label[:3], ["hc", "label", "asst-1"])
        told = dict(x.split(":") for x in label[3].split("=", 1)[1].split(","))
        self.assertEqual(set(told), {"review", "merge", "urgent"})
        self.assertEqual((told["review"], told["merge"]), ("aaaaaa", "bbbbbb"))
        # told: the next urgent line goes alone
        self.k["labels"]["shepherdr.settings"] = label[3].split("=", 1)[1]
        self.status[5] = "working"
        self.news.news_pass({})
        self.status[5] = "ready"
        self.news.news_pass({})
        self.assertFalse(any(x.startswith("<shepherdr-setting") for x in self.sent[-1][1].split("\n")))
        self.assertEqual(len(self.labelled), 1)

    def test_no_notice_without_an_urgent_line_nor_to_a_shell_or_a_chat_just_started(self):
        just_started = self.k_of(settings=None)
        just_started["turn"] = 0
        for k, urgent_line in ((self.k_of(), False), (self.k_of(fg="zsh"), True), (just_started, True)):
            with self.subTest(k=k, urgent=urgent_line):
                self.news_setup(k)
                if urgent_line:
                    self.nth(5)["urgent"] = 1
                self.status[5] = "ready"
                self.news.news_pass({})
                self.assertFalse(any(x.startswith("<shepherdr-setting") for x in self.sent[0][1].split("\n")), self.sent)
                self.assertEqual(self.labelled, [])

    def test_a_shell_in_front_gets_no_mark(self):
        """news_send starts a chat with a shell in front again, its news its first message: the mark never goes that way
        (its new session's settings note says what urgent means, and `list` which tasks are)."""
        self.news_setup(self.k_of(fg="zsh"))
        self.nth(5)["urgent"] = 1
        self.status.update({4: "ready", 5: "ready"})
        self.news.news_pass({})
        self.assertNotIn("urgent=", self.sent[0][1])
        self.assertIn('<shepherdr-news task="SHEP-5" event="ready">"Fix checkout" is ready</shepherdr-news>', self.sent[0][1])

    def test_a_running_chat_never_labelled_hears_what_it_means_first(self):
        """One started before Shepherdr told chats their settings: the notice leads its urgent line too; its label is
        left for settings_pass, which tells it the whole block once."""
        self.news_setup(self.k_of(settings=None))
        self.nth(5)["urgent"] = 1
        self.status[5] = "ready"
        self.news.news_pass({})
        lines = self.sent[0][1].split("\n")
        self.assertTrue(lines[0].startswith('<shepherdr-setting name="urgent"'))
        self.assertEqual(lines[1], '<shepherdr-news task="SHEP-5" event="ready" urgent="yes">"Fix checkout" is ready</shepherdr-news>')
        import shepherdr_task.urgent as urgent
        self.assertEqual(self.labelled, [["hc", "label", "asst-1", f"shepherdr.urgent={urgent._hash()}"]])
        self.assertNotIn("shepherdr.settings", " ".join(self.labelled[0]))

    # ---- the settings note ------------------------------------------------------------------------

    def settings_setup(self):
        AssistantSettings.setUp(self)
        self.write = types.MethodType(AssistantSettings.write, self)
        self.assistant = types.MethodType(AssistantSettings.assistant, self)

    def test_the_row_in_every_chats_settings_note(self):
        self.settings_setup()
        self.assistant()
        note = self.aset.session_note("t5")
        import shepherdr_task.urgent as urgent
        self.assertIn(f"\n- Urgent tasks: {urgent.TEXT}\n", note)
        self.assertIn("urgent", self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"]))
        for words in ("`urgent: true` in `shepherdr-task list --json`", "`urgent=\"yes\"` on its news", "before other tasks'",
                      "as soon as only they can settle it", "only when the person asks", "`shepherdr-task edit <id> --urgent` / `--urgent off`"):
            self.assertIn(words, urgent.TEXT)

    def test_a_running_chat_gets_the_row_once_and_one_a_shell_is_in_front_of_none(self):
        self.settings_setup()
        self.assistant()
        self.aset.session_note("t5")
        told = self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"])
        before = ",".join(f"{k}:{v}" for k, v in told.items() if k != "urgent")  # as an older shepherdr-task labelled it
        self.terminals["t5"]["labels"]["shepherdr.settings"] = before
        self.assistant("t6", "sp2", **{"shepherdr.settings": before})
        self.terminals["t6"]["foreground"] = {"name": "zsh"}  # its agent ended: a plain shell in front
        report = {}
        self.aset.settings_pass(report, {})
        self.assertEqual([a for a, _ in self.sent], ["t5"])  # nothing to t6: sending would start it again
        import shepherdr_task.urgent as urgent
        self.assertEqual(self.sent[0][1], f'<shepherdr-setting name="urgent" value="on" scope="everywhere">{urgent.NOTICE} '
                                          f'{self.aset.NOTICE_END}</shepherdr-setting>')
        self.assertEqual(report["settings"], [{"to": "t5", "changed": ["urgent"]}])
        self.assertIn("urgent", self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"]))
        self.assertEqual(self.terminals["t6"]["labels"]["shepherdr.settings"], before)  # its next start's note says it
        self.write({})
        self.aset.settings_pass({}, {})
        self.assertEqual(len(self.sent), 1)  # once
        # t6's shell, with another setting changed too: that one goes as before, without the row
        self.write({"everywhere": {"tasks": {"merge": "auto"}}})
        self.aset.settings_pass({}, {})
        self.assertEqual([a for a, _ in self.sent], ["t5", "t5", "t6"])
        self.assertNotIn('name="urgent"', self.sent[2][1])
        self.assertIn('name="merge"', self.sent[2][1])

    def test_the_whole_block_to_a_chat_never_labelled_has_the_row_only_while_its_agent_runs(self):
        """settings_pass tells one started before chats were told their settings the whole block once: with its row only
        to a running agent; to a shell in front (sending starts it again) without it."""
        self.settings_setup()
        self.assistant("t5", "sp1")
        self.assistant("t6", "sp2")
        self.terminals["t6"]["foreground"] = {"name": "zsh"}
        self.aset.settings_pass({}, {})
        sent = dict(self.sent)
        self.assertTrue(sent["t5"].startswith('<shepherdr-setting name="all">Your settings: '))
        self.assertIn("\n- Urgent tasks: ", sent["t5"])
        self.assertTrue(sent["t6"].startswith('<shepherdr-setting name="all">Your settings: '))
        self.assertNotIn("Urgent tasks", sent["t6"])
        self.assertNotIn("urgent", self.aset.parse(self.terminals["t6"]["labels"]["shepherdr.settings"]))

    def test_a_chat_the_news_told_hears_it_once(self):
        """Round 2 of its review: a chat never labelled that a news lead told (shepherdr.urgent) gets the whole block without
        the row, and the pass after only notes it, sending nothing; a running chat not told gets it in the block."""
        self.settings_setup()
        import shepherdr_task.urgent as urgent
        self.assistant("t5", "sp1", **{urgent.TOLD: urgent._hash()})
        self.assistant("t7", "sp1")
        self.aset.settings_pass({}, {})
        sent = dict(self.sent)
        self.assertTrue(sent["t5"].startswith('<shepherdr-setting name="all">Your settings: '))
        self.assertNotIn("Urgent tasks", sent["t5"])
        self.assertIn("\n- Urgent tasks: ", sent["t7"])
        self.sent.clear()
        self.write({})  # the next pass at once
        self.aset.settings_pass({}, {})
        self.assertEqual(self.sent, [])
        for addr in ("t5", "t7"):
            self.assertEqual(self.aset.parse(self.terminals[addr]["labels"]["shepherdr.settings"]).get(urgent.KEY), urgent._hash())


class AskingThePerson(unittest.TestCase):
    """Shepherdr's asks in Needs you (dmalis/shepherdr): every Shepherdr chat's settings note says to wait on the person
    with its question tool, never only in plain chat words; it never sends a message of its own, a shell in front never (its
    next start's note says it). Pins the seam: the row rides on assistant_settings.rows, not on templates/assistant.md."""

    setUp = AssistantSettings.setUp
    write = AssistantSettings.write
    assistant = AssistantSettings.assistant

    def test_the_row_in_every_chats_settings_note(self):
        import shepherdr_task.asking as asking
        self.assistant()
        note = self.aset.session_note("t5")
        self.assertIn(f"\n- Asking the person: {asking.TEXT}\n", note)
        self.assertIn("asking", self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"]))
        for words in ("question tool", "AskUserQuestion", "shows under Needs you", "never only in plain chat words",
                      "reply bubbles don't replace it", "optional choices too", "once everything is done"):
            self.assertIn(words, asking.TEXT)
        # dmalis/shepherdr#756: the card that never holds the Assistant's turn, whenever any task is open; the question
        # tool only when nothing else runs; a Codex Assistant always the card
        for words in ('shepherdr-task alert "<the question>" --ask --choice "<your recommendation>"', "While any task is open",
                      "It returns at once", "one news line (event \"answer\")", "only when nothing else runs",
                      "A Codex Assistant always uses Shepherdr's card", "a Ready task's Accept stays on its own card"):
            self.assertIn(words, asking.TEXT)
        self.assertNotIn("end your message with one full question", asking.TEXT)
        self.assertNotIn("--accept", asking.TEXT)   # Shepherdr's hold on #756: the card never accepts a task
        # a settings message never carries a news tag of its own: read as one, it was counted as task news (flow check)
        self.assertNotIn("<shepherdr-news", asking.TEXT)
        # upstream's template is left as it is: the words come from our own module
        with open(os.path.join(BIN, "..", "..", "..", "templates", "assistant.md")) as f:
            self.assertNotIn("Asking the person", f.read())

    def test_alone_to_a_running_chat_and_a_shell_in_front_never(self):
        # dmalis/shepherdr#756: a running Assistant learns the new words at once, the row alone too (before, it waited
        # for another setting to change or its next start, so a running one kept the question tool that holds its
        # turn). A chat whose agent ended (a plain shell in front) is never sent it: its next start's note has it
        self.assistant()
        self.aset.session_note("t5")
        told = self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"])
        before = ",".join(f"{k}:{v}" for k, v in told.items() if k != "asking")  # as the shepherdr-task before this labelled it
        self.terminals["t5"]["labels"]["shepherdr.settings"] = before
        self.assistant("t6", "sp2", **{"shepherdr.settings": before})
        self.terminals["t6"]["foreground"] = {"name": "zsh"}  # its agent ended: a plain shell in front
        self.aset.settings_pass({}, {})
        self.assertEqual([k for k, _ in self.sent], ["t5"])
        self.assertIn('name="asking"', self.sent[0][1])
        self.assertIn("--ask", self.sent[0][1])
        # noted as told on both, so no pass sends it again, and never to the shell
        for k in ("t5", "t6"):
            self.assertIn("asking", self.aset.parse(self.terminals[k]["labels"]["shepherdr.settings"]))
        self.sent.clear()
        self.aset.settings_pass({}, {})
        self.assertEqual(self.sent, [])
        # another setting changed: it rides along to the running chat, never to the shell
        self.terminals["t5"]["labels"]["shepherdr.settings"] = before
        self.terminals["t6"]["labels"]["shepherdr.settings"] = before
        self.write({"everywhere": {"tasks": {"merge": "auto"}}})
        self.aset.settings_pass({}, {})
        sent = dict(self.sent)
        self.assertIn('name="asking"', sent["t5"])
        self.assertIn('name="merge"', sent["t5"])
        self.assertNotIn('name="asking"', sent["t6"])
        self.assertIn('name="merge"', sent["t6"])

    def test_every_running_assistant_gets_the_new_words_once(self):
        # Shepherdr's targeted fix for dmalis/shepherdr#756: the row's digest moved with its new words, so an Assistant
        # told the question-tool words before is sent the card's words once, and never again
        import hashlib
        import shepherdr_task.asking as asking
        before = ("when you wait on the person for a decision or an answer, ask with your question tool (Claude Code: "
                  "AskUserQuestion), a card that shows under Needs you and can be answered from anywhere, never only in "
                  "plain chat words: reply bubbles don't replace it. This holds for optional choices too, such as what to "
                  "work on next once everything is done: name the choice on the card, your recommendation first. Only if "
                  "your CLI has no such tool, end your message with one full question.")
        old = hashlib.sha1(before.encode()).hexdigest()[:6]
        self.assertNotEqual(self.aset.digest([{"key": "asking", "text": asking.TEXT}]), f"asking:{old}")
        self.assistant()
        self.aset.session_note("t5")
        told = self.aset.parse(self.terminals["t5"]["labels"]["shepherdr.settings"])
        told["asking"] = old   # as an Assistant running since the words before
        self.terminals["t5"]["labels"]["shepherdr.settings"] = ",".join(f"{k}:{v}" for k, v in told.items())
        self.aset.settings_pass({}, {})
        self.assertEqual([k for k, _ in self.sent], ["t5"])
        self.assertIn("--ask", self.sent[0][1])
        self.sent.clear()
        self.aset.settings_pass({}, {})
        self.assertEqual(self.sent, [])

    def test_the_whole_block_to_a_shell_in_front_leaves_it_out(self):
        self.assistant("t5", "sp1")
        self.assistant("t6", "sp2")
        self.terminals["t6"]["foreground"] = {"name": "zsh"}
        self.aset.settings_pass({}, {})
        sent = dict(self.sent)
        self.assertIn("\n- Asking the person: ", sent["t5"])
        self.assertTrue(sent["t6"].startswith('<shepherdr-setting name="all">Your settings: '))
        self.assertNotIn("Asking the person", sent["t6"])


class OwnCallNote(unittest.TestCase):
    """Assistant keeps its own calls: `shepherdr-task own-call` holds one news line for the space's running Assistant,
    once per ask, through news.hold (the one Delivery path). The store is a throwaway folder; hc is faked: the space's
    Assistant is a dict, nothing is sent."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.own_call as own
        self.own = own
        self.dir = tempfile.mkdtemp()
        self.held = []
        self.running = {"shop": "t9"}
        for p in (mock.patch.object(own, "TOLD", os.path.join(self.dir, ".own-calls.json")),
                  mock.patch.object(own, "coordinator_in", lambda space: self.running.get(space))):
            p.start()
            self.addCleanup(p.stop)

    def hold(self, to, text, how="send", **kw):
        self.held.append((to, text, how, kw.get("mark")))

    def test_held_once_per_ask_for_the_space_assistant(self):
        self.assertEqual(self.own.tell("shop", "chat:shop:7", "landing", "Can you Mark as done the fix?", hold=self.hold), "held")
        self.assertEqual(self.own.tell("shop", "chat:shop:7", "landing", "Can you Mark as done the fix?", hold=self.hold), "told already")
        self.assertEqual(len(self.held), 1)
        to, text, how, mark = self.held[0]
        self.assertEqual((to, how, mark), ("t9", "news", "own-call:chat:shop:7"))
        self.assertIn('<shepherdr-news event="own-call" about="landing">', text)
        self.assertIn("Can you Mark as done the fix?", text)
        self.assertIn("own call", text)
        # a later turn's ask is a new one
        self.assertEqual(self.own.tell("shop", "chat:shop:8", "landing", "Mark it as done?", hold=self.hold), "held")

    def test_no_assistant_running_holds_nothing_and_keeps_it_untold(self):
        self.running = {}
        self.assertEqual(self.own.tell("shop", "chat:shop:7", "retry", "Retry the checks?", hold=self.hold), "no assistant")
        self.running = {"shop": "t9"}
        self.assertEqual(self.own.tell("shop", "chat:shop:7", "retry", "Retry the checks?", hold=self.hold), "held")

    def test_the_command_refuses_an_unknown_subject(self):
        args = types.SimpleNamespace(space="shop", key="k", about="deploy", words="Deploy?", json=False)
        with self.assertRaises(self.own.Fail):
            self.own.cmd_own_call(args)
        self.assertEqual(self.held, [])
