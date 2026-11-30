"""The Assistant gets a long vision's text itself (dmalis/shepherdr#620): a Claude Code Assistant on a project with a
vision starts with `--append-system-prompt-file <a fresh copy>`, its session note then carries no vision text.

Covered: the argv a start gets (the flag and its file, holding the text; only the path in the argv), without a vision,
with the plugin or the project's own switch off, a CLI without the flag, Codex, the person's own file flag; a resume
(the old copy replaced, the snapshot switch only when the copy changed, a copy that is gone); the restart parsers keeping
the flag with its value (revive.py here, core/agents.js in core/vision-start.test.js); the session note (no text, the
"changed since" line); Settings' words; the start's sh line, equal in its three places and run for real by sh."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from herdr_task import revive, vision, vision_start  # noqa: E402
import test_project_vision  # noqa: E402  (its Base only: a throwaway repo and settings file)

TEXT = test_project_vision.PLAIN + "A line of direction for this project.\n" * 240   # 9 KB: too long for the note
HELP = ("  --append-system-prompt <prompt>  Add text\n  --system-prompt-snapshot <on|off>  Record the system prompt\n"
        "  --bare  Explicitly provide context via: --system-prompt[-file], --append-system-prompt[-file], --add-dir\n")


class Base(test_project_vision.Base):
    def setUp(self):
        super().setUp()
        self.files = tempfile.mkdtemp(prefix="vision-start-")
        self.addCleanup(shutil.rmtree, self.files, True)
        self.patch(vision_start, "FILES", self.files)
        records = tempfile.mkdtemp(prefix="vision-records-")
        self.addCleanup(shutil.rmtree, records, True)
        self.patch(vision_start, "CONVERSATIONS", os.path.join(records, "conversations"))
        self.patch(vision_start, "LAUNCHES", os.path.join(records, "launches"))
        self.help = HELP
        self.patch(vision_start, "help_of", lambda prog: self.help)
        self.put(self.main, "VISION.md", TEXT)

    def start(self, argv):
        return vision_start.with_vision(argv, self.main)

    def ours(self, argv):
        i = argv.index(vision_start.FLAG)
        return argv[i + 1]


class Start(Base):
    def test_a_claude_assistant_gets_the_flag_and_a_file_holding_the_text(self):
        argv = self.start(["claude", "--model", "opus", "first words"])
        self.assertEqual(argv[:3], ["claude", vision_start.FLAG, self.ours(argv)])
        self.assertEqual(argv[3:], ["--model", "opus", "first words"])
        p = self.ours(argv)
        self.assertEqual(os.path.dirname(p), self.files)   # Shepherdr's own store, never ~/.claude or the project
        with open(p, encoding="utf-8") as f:
            self.assertEqual(f.read(), TEXT)
        # only its path is in the argv (hc labels, Settings' launch lines), never the text
        self.assertFalse(any("kiwi-orchard-7" in a for a in argv))
        self.assertNotIn(vision_start.SNAPSHOT, argv)   # a fresh conversation records it as it is
        self.assertEqual(vision_start.sha_of(p), vision.sha(TEXT))

    def test_the_whole_text_up_to_the_cap_and_nothing_over_it(self):
        self.put(self.main, "VISION.md", "x" * (vision.CAP - 10) + "\n")
        self.assertIn(vision_start.FLAG, self.start(["claude"]))
        self.put(self.main, "VISION.md", "x" * (vision.CAP + 1))
        self.assertEqual(self.start(["claude"]), ["claude"])

    def test_nothing_is_added_without_a_vision_or_with_it_off(self):
        os.remove(os.path.join(self.main, "VISION.md"))
        self.assertEqual(self.start(["claude", "--model", "opus"]), ["claude", "--model", "opus"])
        self.put(self.main, "VISION.md", TEXT)
        self.off()
        self.assertEqual(self.start(["claude"]), ["claude"])
        self.assertEqual(os.listdir(self.files), [])   # plugin off: no file either
        self.use({"repos": {self.main: {"tasks": {"vision": False}}}})
        self.assertEqual(self.start(["claude"]), ["claude"])

    def test_a_cli_without_the_flag_keeps_the_note(self):
        self.help = "  --append-system-prompt <prompt>  Add text\n"
        self.assertEqual(self.start(["claude"]), ["claude"])
        self.assertEqual(os.listdir(self.files), [])

    def test_codex_and_the_person_s_own_file_flag_are_left_as_they_are(self):
        self.assertEqual(self.start(["codex", "--no-daemon"]), ["codex", "--no-daemon"])
        own = ["claude", vision_start.FLAG, "/somewhere/mine.md"]
        self.assertEqual(self.start(own), own)

    def test_after_a_wrapper_it_goes_after_the_claude_word(self):
        argv = self.start(["sh", "-c", "x", "herdr-guard", "/usr/bin/claude", "--add-dir", "/a"])
        self.assertEqual(argv[4:6], ["/usr/bin/claude", vision_start.FLAG])
        self.assertEqual(argv[-2:], ["--add-dir", "/a"])

    def test_a_failure_never_stops_the_start(self):
        first = self.start(["claude", "--model", "opus"])
        self.patch(vision_start, "copy_for", lambda *a: (_ for _ in ()).throw(OSError("read-only")))
        self.assertEqual(self.start(["claude"]), ["claude"])
        # an earlier start's flag never points Claude Code at a copy that can't be written again
        os.remove(self.ours(first))
        self.assertEqual(self.start(first), ["claude", "--model", "opus"])

    def test_beside_the_text_flag_only_where_claude_code_takes_both(self):
        # the CLI reference: --append-system-prompt with --append-system-prompt-file from 2.1.283
        own = ["claude", "--append-system-prompt", "Be brief."]
        self.patch(vision_start, "version_of", lambda prog="claude": (2, 1, 270))
        self.assertEqual(self.start(own), own)
        self.patch(vision_start, "version_of", lambda prog="claude": None)
        self.assertEqual(self.start(own), own)
        self.patch(vision_start, "version_of", lambda prog="claude": (2, 1, 283))
        self.assertEqual(self.start(own)[1], vision_start.FLAG)
        self.assertEqual(vision_start.with_vision(["claude"], self.main)[1], vision_start.FLAG)   # no text flag: any


class Resume(Base):
    def ran(self, argv, session="abc"):
        """The tick's record of a running conversation (revive.record_of): its agent's own argv."""
        vision_start.note_conversation(session, argv)

    def test_a_resume_of_a_conversation_started_with_it_gets_a_fresh_copy_and_the_switch(self):
        first = self.start(["claude", "--model", "opus"])
        self.ran(first)
        old = self.ours(first)
        # the restart parsers keep the flag with its value (revive.base_argv), then it resumes
        kind, base = revive.base_argv([*first, "--resume", "abc"])
        self.assertEqual(base, first)
        again = self.start(revive.resume_argv(kind, base, "abc"))
        self.assertEqual(again.count(vision_start.FLAG), 1)
        self.assertEqual(self.ours(again), old)
        # its recorded prompt holds a copy: the one given now is used
        self.assertEqual(again[3:5], [vision_start.SNAPSHOT, "off"])
        self.put(self.main, "VISION.md", TEXT + "One more line.\n")
        changed = self.start(revive.resume_argv(*revive.base_argv(again), "abc"))
        p = self.ours(changed)
        self.assertNotEqual(p, old)
        self.assertEqual(changed[1:5], [vision_start.FLAG, p, vision_start.SNAPSHOT, "off"])
        self.assertEqual(changed[-2:], ["--resume", "abc"])
        with open(p, encoding="utf-8") as f:
            self.assertTrue(f.read().endswith("One more line.\n"))
        # resumed again and again: Shepherdr's own flags come out and go back in, once
        twice = self.start(revive.resume_argv(*revive.base_argv(changed), "abc"))
        thrice = self.start(revive.resume_argv(*revive.base_argv(twice), "abc"))
        self.assertEqual(thrice, changed)
        # a fresh conversation from that argv (restart.sh's handoff): Shepherdr's switch comes out, its flag is new
        fresh = self.start(revive.base_argv(thrice)[1])
        self.assertEqual(fresh, ["claude", vision_start.FLAG, p, "--model", "opus"])

    def test_a_conversation_never_given_one_gets_no_switch(self):
        # the reviewer's repro: one start with the vision, switched off, a new chat; its resumes get no switch
        self.ran(self.start(["claude"]), "abc")
        self.off()
        new = self.start(["claude"])
        self.ran(new, "new1")
        self.assertEqual(self.start([*new, "--resume", "new1"]), ["claude", "--resume", "new1"])
        # vision on again: a conversation from before it (or one Shepherdr has no record of) gets the flag alone; its
        # first prompt stays, and its note says to read the current file
        self.use({})
        argv = self.start(["claude", "--resume", "new1"])
        self.assertEqual(argv[1], vision_start.FLAG)
        self.assertNotIn(vision_start.SNAPSHOT, argv)
        self.ran(argv, "new1")   # a resume without the switch: its prompt didn't take our file
        self.assertFalse(vision_start.had_file("new1"))
        self.assertNotIn(vision_start.SNAPSHOT, self.start(["claude", "--continue"]))   # no id: no record to go by

    def test_a_record_without_our_words_goes_by_the_conversation(self):
        # the web's restart records the launch's argv from before the sh line ran: no flag of ours, no switch
        self.ran(self.start(["claude"]))
        self.put(self.main, "VISION.md", TEXT + "B\n")
        for _ in range(2):
            argv = self.start(["claude", "--model", "opus", "--resume", "abc"])
            self.assertEqual(argv[1], vision_start.FLAG)
            self.assertEqual(argv[3:5], [vision_start.SNAPSHOT, "off"])
            with open(self.ours(argv), encoding="utf-8") as f:
                self.assertTrue(f.read().endswith("B\n"))
        self.assertNotIn(vision_start.SNAPSHOT, self.start(["claude", "--model", "opus", "--resume", "xyz"]))

    def test_the_person_s_own_snapshot_choice_stays(self):
        self.ran(self.start(["claude"]))
        argv = self.start(["claude", vision_start.SNAPSHOT, "on", "--resume", "abc"])
        self.assertEqual(argv.count(vision_start.SNAPSHOT), 1)
        self.assertEqual(argv[-4:], [vision_start.SNAPSHOT, "on", "--resume", "abc"])

    def test_a_cli_without_the_snapshot_flag_resumes_without_it(self):
        self.ran(self.start(["claude"]))
        self.help = HELP.replace(vision_start.SNAPSHOT, "--other")
        argv = self.start(["claude", "--resume", "abc"])
        self.assertIn(vision_start.FLAG, argv)
        self.assertNotIn(vision_start.SNAPSHOT, argv)

    def test_a_copy_that_is_gone_is_written_again(self):
        first = self.start(["claude"])
        os.remove(self.ours(first))
        again = self.start([*first, "--resume", "abc"])
        self.assertTrue(os.path.isfile(self.ours(again)))

    def test_the_flag_is_dropped_once_there_is_nothing_to_give(self):
        first = self.start(["claude", "--model", "opus"])
        self.ran(first)
        self.off()
        # its recorded prompt holds the vision: resumes rebuild it, now and at each later one, through its own record
        # or one that lost our words
        off = ["claude", vision_start.SNAPSHOT, "off", "--model", "opus", "--resume", "abc"]
        self.assertEqual(self.start([*first, "--resume", "abc"]), off)
        kind, base = revive.base_argv(off)
        self.assertEqual(self.start(revive.resume_argv(kind, base, "abc")), off)
        self.assertEqual(self.start(["claude", "--model", "opus", "--resume", "abc"]), off)
        # the vision back on: the flag again, the switch once, right after it
        self.use({})
        back = self.start(revive.resume_argv(kind, base, "abc"))
        self.assertEqual(back[1], vision_start.FLAG)
        self.assertEqual((back.count(vision_start.SNAPSHOT), back[3:5]), (1, [vision_start.SNAPSHOT, "off"]))
        # off again, then a fresh conversation: nothing of Shepherdr's at all
        self.off()
        kind, base = revive.base_argv(self.start(revive.resume_argv(*revive.base_argv(back), "abc")))
        self.assertEqual(self.start(base), ["claude", "--model", "opus"])

    def test_switch_off_holds_after_its_copy_expired_or_went(self):
        first = self.start(["claude", "--model", "opus"])
        self.ran(first)
        old = time.time() - 31 * 86400
        os.utime(self.ours(first), (old, old))
        self.put(self.main, "VISION.md", TEXT + "B\n")
        self.start(["claude"])   # the next copy's housekeeping removes the expired one
        self.assertFalse(os.path.exists(self.ours(first)))
        self.off()
        kind, base = revive.base_argv([*first, "--resume", "abc"])
        self.assertEqual(self.start(revive.resume_argv(kind, base, "abc"))[1:3], [vision_start.SNAPSHOT, "off"])
        # the copies all gone too: the conversation's record still says it took one
        shutil.rmtree(vision_start.FILES)
        self.assertEqual(self.start(revive.resume_argv(kind, base, "abc"))[1:3], [vision_start.SNAPSHOT, "off"])

    def test_a_copy_that_cannot_be_written_on_a_resume_still_rebuilds(self):
        first = self.start(["claude"])
        self.ran(first)
        self.patch(vision_start, "copy_for", lambda *a: (_ for _ in ()).throw(OSError("read-only")))
        self.assertEqual(self.start([*first, "--resume", "abc"]), ["claude", vision_start.SNAPSHOT, "off", "--resume", "abc"])

    def test_a_cli_put_back_without_the_switch_drops_only_shepherdr_s(self):
        first = self.start(["claude", "--model", "opus"])
        self.ran(first)
        ours = self.start(revive.resume_argv(*revive.base_argv([*first, "--resume", "abc"]), "abc"))
        self.off()
        lead = self.start(revive.resume_argv(*revive.base_argv(ours), "abc"))
        self.assertEqual(lead[1:3], [vision_start.SNAPSHOT, "off"])
        self.help = HELP.replace(vision_start.SNAPSHOT, "--other")   # a Claude Code before 2.1.257
        self.assertEqual(self.start(revive.resume_argv(*revive.base_argv(lead), "abc")), ["claude", "--model", "opus", "--resume", "abc"])
        self.use({})
        argv = self.start(ours)   # Shepherdr's switch right after its flag's value
        self.assertNotIn(vision_start.SNAPSHOT, argv)
        self.assertEqual(argv[1], vision_start.FLAG)
        # the person's own stays, wherever it is (the CLI refusing it is theirs to see); only an argv exactly as
        # Shepherdr made it counts as Shepherdr's
        for own in (["claude", "--model", "opus", vision_start.SNAPSHOT, "off", "--resume", "abc"],
                    ["claude", vision_start.SNAPSHOT, "off", "--model", "sonnet", "--resume", "abc"]):
            self.assertEqual(self.start(own)[3:], own[1:])

    def test_no_switch_where_no_copy_was_given(self):
        os.remove(os.path.join(self.main, "VISION.md"))
        self.assertEqual(self.start(["claude", "--resume", "abc"]), ["claude", "--resume", "abc"])
        self.off()
        self.assertEqual(self.start(["claude", "--resume", "abc"]), ["claude", "--resume", "abc"])

    def test_the_person_s_own_leading_switch_is_never_taken(self):
        own = ["claude", vision_start.SNAPSHOT, "off", "--model", "opus"]
        self.off()
        self.assertEqual(self.start(own), own)
        self.assertEqual(self.start([*own, "--resume", "abc"]), [*own, "--resume", "abc"])
        self.use({})
        argv = self.start(own)
        self.assertEqual(argv[1:3], [vision_start.FLAG, self.ours(argv)])
        self.assertEqual(argv[3:], own[1:])
        self.ran(argv)
        # Shepherdr's flag right before it: its next restarts keep theirs, and none is added beside it
        again = self.start([*revive.base_argv(argv)[1], "--resume", "abc"])
        self.assertEqual(again.count(vision_start.SNAPSHOT), 1)
        self.assertEqual(revive.base_argv(again)[1][3:], own[1:])
        # a switch Shepherdr gave this project's other resumes never costs their command its own
        self.off()
        self.assertEqual(self.start(["claude", "--resume", "abc"])[1:3], [vision_start.SNAPSHOT, "off"])
        self.assertEqual(self.start(own), own)
        self.assertEqual(self.start([*own, "--resume", "abc"]), [*own, "--resume", "abc"])

    real_write = staticmethod(vision_start._write)

    def test_the_tick_records_each_conversation_from_its_agent_s_argv(self):
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "herdr_task", "revive.py")) as f:
            src = f.read()
        self.assertIn('    sid, log = session_of(pid)\n    if not sid:\n        return None\n    from .vision_start import '
                      'note_conversation\n    note_conversation(sid, fg.get("argv"))', src)
        p = self.ours(self.start(["claude"]))
        vision_start.note_conversation("../x", ["claude", vision_start.FLAG, p])   # never a path out of the store
        self.assertEqual(os.listdir(vision_start.CONVERSATIONS) if os.path.isdir(vision_start.CONVERSATIONS) else [], [])
        vision_start.note_conversation("abc", ["claude", "--model", "opus"])
        self.assertFalse(vision_start.had_file("abc"))
        self.patch(vision_start, "_write", lambda *a: (_ for _ in ()).throw(OSError("read-only")))
        vision_start.note_conversation("abc", ["claude", vision_start.FLAG, p])   # a store it can't write: no raise
        self.patch(vision_start, "_write", self.real_write)
        vision_start.note_conversation("abc", ["claude", vision_start.FLAG, p, vision_start.SNAPSHOT, "off", "--resume", "abc"])
        self.assertTrue(vision_start.had_file("abc"))

    def test_revive_keeps_a_file_flag_and_its_value_together(self):
        kind, out = revive.base_argv(["claude", "--append-system-prompt-file", "/x/y.md", "--system-prompt-snapshot",
                                      "off", "--resume", "abc", "hello"])
        self.assertEqual(out, ["claude", "--append-system-prompt-file", "/x/y.md", "--system-prompt-snapshot", "off"])


class Note(Base):
    def note(self, k):
        from herdr_task import assistant_settings as a
        self.patch(a, "hc_json", lambda *x: k)
        self.patch(a, "run", lambda *x, **y: None)
        self.patch(a, "space_folder", lambda space, d=None: self.main)
        return a.session_note("t1")

    def test_with_the_flag_the_note_has_no_text_and_says_when_it_changed(self):
        argv = self.start(["claude"])
        k = {"labels": {"herdr.role": "coordinator", "herdr.space": "sp1"}, "argv": ["sh", "-c", "…"],
             "foreground": {"argv": argv}}
        note = self.note(k)
        self.assertNotIn("kiwi-orchard-7", note)
        self.assertNotIn("too long for this note", note)
        self.assertIn("This space's project vision (VISION.md) is in your instructions", note)
        # no "read it before you shape work" for what it already has; another project's still by command
        self.assertNotIn(vision.HOW, note)
        self.assertIn(vision_start.HOW_GIVEN, note)
        self.assertNotIn(f"herdr-task vision --folder {self.main}", note)
        self.put(self.main, "VISION.md", TEXT + "Changed.\n")
        note = self.note(k)
        self.assertNotIn("kiwi-orchard-7", note)
        self.assertIn("This space's project vision (VISION.md) changed since this session started: your instructions "
                      f"have the earlier copy. Run `herdr-task vision --folder {self.main}` to read the new one", note)

    def test_without_the_flag_it_is_today_s_note(self):
        k = {"labels": {"herdr.role": "coordinator", "herdr.space": "sp1"}, "foreground": {"argv": ["claude"]}}
        self.assertIn("too long for this note", self.note(k))
        # the launch line still has an earlier start's words: the agent's own argv says what it got
        first = self.start(["claude"])
        k = {"labels": {"herdr.role": "coordinator", "herdr.space": "sp1"}, "argv": ["sh", "-c", "…", "x", *first],
             "foreground": {"argv": ["claude", "--resume", "abc"]}}
        self.assertEqual(vision_start.started_with(k), (None, False))
        self.assertIn("too long for this note", self.note(k))
        self.assertEqual(vision_start.started_with({"argv": first}), (self.ours(first), True))   # no foreground: the launch's

    def test_a_resume_that_may_reuse_its_recorded_prompt_gets_the_command(self):
        # the person's own snapshot switch on (or a CLI without the switch): its prompt may hold an earlier copy
        argv = self.start(["claude", vision_start.SNAPSHOT, "on", "--resume", "abc"])
        k = {"labels": {"herdr.role": "coordinator", "herdr.space": "sp1"}, "foreground": {"argv": argv}}
        self.assertEqual(vision_start.started_with(k), (self.ours(argv), False))
        note = self.note(k)
        self.assertNotIn("kiwi-orchard-7", note)
        self.assertIn("this resumed conversation may use an earlier copy it recorded. Run "
                      f"`herdr-task vision --folder {self.main}` to read the current one", note)
        # a conversation Shepherdr has no record of taking a copy: no switch, so not sure either
        argv = self.start(["claude", "--resume", "abc"])
        self.assertEqual(vision_start.started_with({"foreground": {"argv": argv}}), (self.ours(argv), False))
        # one that took a copy (the tick's record): Shepherdr's switch, so sure
        vision_start.note_conversation("abc", self.start(["claude"]))
        argv = self.start(["claude", "--resume", "abc"])
        self.assertEqual(vision_start.started_with({"foreground": {"argv": argv}}), (self.ours(argv), True))


class Settings(Base):
    def setUp(self):
        super().setUp()
        self.patch(vision_start, "installed", lambda prog: f"/bin/{prog}")

    def test_it_says_how_the_assistant_gets_it(self):
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "instructions")
        self.use({"everywhere": {"coordinator": {"agent": "codex"}}})
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "command")
        self.patch(vision_start, "installed", lambda prog: None if prog == "codex" else f"/bin/{prog}")
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "instructions")   # starts the template's
        self.use({})
        self.help = ""
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "command")
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", test_project_vision.PLAIN), "note")

    def test_a_pick_in_the_space_s_chat_comes_first(self):
        # the service starts the agent picked in a space's chat before its first message (service/main.ts
        # assistantPick, core/agents.js CHOICE_KEY), kept in its own "shepherdr" document (service/store.ts DOC)
        from herdr_task import base
        state = tempfile.mkdtemp(prefix="vision-state-")
        self.addCleanup(shutil.rmtree, state, True)
        p = mock.patch.dict(os.environ, {"XDG_STATE_HOME": state})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(vision_start.PICKS_ENV, None)
        d = os.path.join(state, "herdr-core", base.SESSION)
        os.makedirs(d)
        picks = {"sp1": {"agent": "codex", "model": "x"}, "sp2": {"agent": "other"}}
        with open(os.path.join(d, "docs.json"), "w") as f:
            json.dump({"shepherdr": {"version": 3, "value": {"coordinator.choice": picks}},
                       "herdr-app": {"value": {"coordinator.choice": {"sp2": {"agent": "codex"}}}}}, f)
        self.assertEqual(vision_start.chat_pick("sp1"), "codex")
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT, "sp1"), "command")
        self.assertIsNone(vision_start.chat_pick("sp2"))   # another document's key is not the service's
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT, "sp2"), "instructions")
        # the service's look passes its own picks (another machine may serve): those, not the file's
        os.environ[vision_start.PICKS_ENV] = json.dumps({"sp2": "codex"})
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT, "sp2"), "command")
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT, "sp1"), "instructions")
        with open(os.path.join(ROOT, "service", "store.ts")) as f:
            self.assertIn('export const DOC = "shepherdr";', f.read())
        with open(os.path.join(ROOT, "service", "main.ts")) as f:
            src = f.read()
        self.assertIn("compat.assistantPick = (space) => choiceOf(model.value(CHOICE_KEY), space) ?? settings.role(space, \"coordinator\");", src)
        self.assertIn("picks: chatPicks(model.value(CHOICE_KEY))", src)
        with open(os.path.join(ROOT, "core", "agents.js")) as f:
            self.assertIn(f'export const CHOICE_KEY = "{vision_start.CHOICE_KEY}";', f.read())

    def test_each_space_is_said_by_its_name_when_they_differ(self):
        from herdr_task import launch
        spaces = [{"id": "sp1", "folder": self.main, "name": "shop"}, {"id": "sp2", "folder": self.main, "name": "shop-2"},
                  {"id": "sp3", "folder": tempfile.gettempdir(), "name": "elsewhere"}]
        self.patch(launch, "core_spaces", lambda: spaces)
        self.use({"spaces": {"sp1": {"coordinator": {"agent": "codex"}}, "sp3": {"coordinator": {"agent": "codex"}}}})
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT, "sp1"), "command")
        self.assertEqual(vision.assistant_ways(self.main, "VISION.md", TEXT),
                         ("instructions", [{"way": "command", "spaces": ["shop"]}, {"way": "instructions", "spaces": ["shop-2"]}]))
        # its only space here has its own: that space's way, not the shared settings'
        del spaces[1]
        self.assertEqual(vision.assistant_ways(self.main, "VISION.md", TEXT), ("command", []))
        # no space here: the shared settings'
        self.patch(launch, "core_spaces", lambda: [])
        self.assertEqual(vision.assistant_ways(self.main, "VISION.md", TEXT), ("instructions", []))

    def test_as_the_start_decides(self):
        from herdr_task import settings
        d = tempfile.mkdtemp(prefix="vision-templates-")
        self.addCleanup(shutil.rmtree, d, True)
        self.patch(settings, "TEMPLATES", d)
        with open(os.path.join(d, "assistant.md"), "w") as f:
            f.write(f"---\nname: assistant\ncommand: claude {vision_start.FLAG} /mine.md\n---\nYou are Shepherdr.\n")
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "command")   # its own file: the note's way
        self.use({"everywhere": {"coordinator": {"argv": ["claude", "--append-system-prompt", "Be brief."]}}})
        self.patch(vision_start, "version_of", lambda prog="claude": (2, 1, 270))
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "command")
        self.patch(vision_start, "version_of", lambda prog="claude": (2, 1, 300))
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "instructions")


class Stock(Base):
    """revive's start of the stock assistant template (no conversation to resume) runs the same line."""

    def setUp(self):
        super().setUp()
        from herdr_task import settings
        self.dir = tempfile.mkdtemp(prefix="vision-templates-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.patch(settings, "TEMPLATES", self.dir)

    def template(self, command):
        with open(os.path.join(self.dir, "assistant.md"), "w") as f:
            f.write(f"---\nname: assistant\ndescription: d\ncommand: {command}\n---\nYou are Shepherdr.\n")

    def test_a_one_off_copy_runs_the_line_then_goes(self):
        self.template("claude")
        one, done = vision_start.stock_start("assistant", self.main)
        self.assertTrue(one.startswith("herdr-assistant-"))
        with open(os.path.join(self.dir, f"{one}.md")) as f:
            src = f.read()
        self.assertIn(f"name: {one}\n", src)
        from herdr_task import guard, launch
        # the service's start line (core/clean-env.js wrappedCommand) with the vision's line before it execs
        self.assertIn(f"\ncommand: {launch.CLEAN_ENV} {vision_start.AGENT_PATH} {guard.GUARD_SH} set -- claude; "
                      f'{vision_start.MCP_WRAP} {vision_start.ASSISTANT_SH} exec "$@"\n', src)
        self.assertTrue(src.endswith("---\nYou are Shepherdr.\n"))   # the template's own words
        done()
        self.assertEqual(os.listdir(self.dir), ["assistant.md"])

    def test_its_command_runs_for_real_on_a_bare_path(self):
        # a linked machine's holder has only /usr/bin:/bin: herdr-task and claude are found in ~/.local/bin, the guard
        # first on the PATH, the vision's flag in the argv
        self.template("exec claude --model opus")
        one, done = vision_start.stock_start("assistant", self.main)
        self.addCleanup(done)
        with open(os.path.join(self.dir, f"{one}.md")) as f:
            cmd = re.search(r"^command: (.+)$", f.read(), re.M).group(1)
        home = tempfile.mkdtemp(prefix="vision-home-", dir=os.environ["HOME"])   # inside home_guard's throwaway HOME
        self.addCleanup(shutil.rmtree, home, True)
        b = os.path.join(home, ".local", "bin")
        os.makedirs(b)
        with open(os.path.join(b, "claude"), "w") as f:
            f.write("#!/bin/sh\nif [ \"$1\" = --help ]; then cat <<'E'\n" + HELP + "E\nexit 0\nfi\n"
                    "printf 'guard=%s\\n' \"${HERDR_GUARD_LIVE:-}\"; printf '%s\\n' \"$@\"\n")
        os.chmod(os.path.join(b, "claude"), 0o755)
        os.symlink(os.path.join(ROOT, "mods", "tasks", "bin", "herdr-task"), os.path.join(b, "herdr-task"))
        store = os.path.join(home, "store")
        env = {"PATH": "/usr/bin:/bin", "HOME": home, "HERDR_TASK_STORE": store, "HC_SESSION": "vision-test"}
        out = subprocess.run(["sh", "-c", cmd], cwd=self.main, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, universal_newlines=True, timeout=60).stdout.splitlines()
        self.assertEqual(out[0], "guard=vision-test", out)
        self.assertEqual(out[1], vision_start.FLAG, out)
        self.assertTrue(out[2].startswith(os.path.join(store, ".vision", "assistant") + "/"), out)
        self.assertEqual(out[3:], ["--model", "opus"])

    def test_another_agent_or_no_template_starts_as_it_was(self):
        self.template("codex")
        self.assertEqual(vision_start.stock_start("assistant", self.main)[0], "assistant")
        os.remove(os.path.join(self.dir, "assistant.md"))
        self.assertEqual(vision_start.stock_start("assistant", self.main)[0], "assistant")
        self.assertEqual(os.listdir(self.dir), [])

    def test_revive_starts_it_and_removes_it(self):
        self.template("claude")
        ran = []
        self.patch(revive, "run", lambda argv, **kw: ran.append((argv, os.listdir(self.dir))) or
                   subprocess.CompletedProcess(argv, 1, "", ""))
        k = {"address": "t1", "labels": {"herdr.role": "coordinator"}, "cwd": self.main, "foreground": {"argv": ["zsh"]}}
        self.patch(revive, "hc_json", lambda *a: k)
        self.patch(revive, "front", lambda k: "shell")
        self.patch(revive, "RESTARTS", os.path.join(self.dir, "restarts.json.tmp"))
        revive.restart_assistant(k, "hello")
        argv, there = next((a, d) for a, d in ran if a[:2] == ["hc", "run"])
        self.assertEqual(argv[-1], "hello")
        self.assertTrue(argv[-2].startswith("herdr-assistant-"), argv)
        self.assertIn(f"{argv[-2]}.md", there)   # there while hc starts it
        self.assertEqual(sorted(x for x in os.listdir(self.dir) if x.endswith(".md")), ["assistant.md"])


class Shell(Base):
    def test_its_line_is_the_same_in_its_three_places(self):
        with open(os.path.join(ROOT, "core", "vision-start.js")) as f:
            js = re.search(r"VISION_START = '(.+)';\n", f.read()).group(1)
        with open(os.path.join(ROOT, "service", "restart.sh")) as f:
            sh = re.search(r"\[ \"\$role\" = coordinator \] && mcpwrap\+=' (.+)'\n", f.read()).group(1)
        self.assertEqual(js, vision_start.ASSISTANT_SH)
        self.assertEqual(sh, vision_start.ASSISTANT_SH)
        with open(os.path.join(ROOT, "core", "clean-env.js")) as f:   # the stock start's copy of the service's line
            src = f.read()
        self.assertEqual(re.search(r"^export const AGENT_PATH = `(.+)`;$", src, re.M).group(1).replace("\\$", "$"),
                         vision_start.AGENT_PATH)
        self.assertEqual(re.search(r"^export const MCP_WRAP = `(.+)`;$", src, re.M).group(1), vision_start.MCP_WRAP)
        self.assertIn('`${CLEAN_ENV} ${AGENT_PATH} ${GUARD} set -- ${String(cmd).trim().replace(/^exec\\s+/, "")}; '
                      '${MCP_WRAP} exec "$@"`', src)
        with open(os.path.join(ROOT, "service", "spaces.ts")) as f:   # the service's fresh start: Assistants only
            self.assertIn('name === "assistant" ? withVision(startCommand(cmd)) : startCommand(cmd)', f.read())
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "herdr_task", "revive.py")) as f:   # herdr-task's restart
            src = f.read()
        self.assertIn("argv = with_vision(argv, cwd, space_of(k))", src)
        self.assertIn('one, done = stock_start("assistant", cwd)', src)   # and its stock start

    def test_restart_sh_runs_it_for_an_assistant_only(self):
        # its own lines up to the start command, with the role as hc get says it: the resume's sh -c and the
        # handoff's template both run $mcpwrap
        with open(os.path.join(ROOT, "service", "restart.sh")) as f:
            src = f.read()
        part = src[src.index("mcpwrap='"):src.index("# A coordinator restarted without an argv")]
        for role, has in (("coordinator", True), ("worker", False)):
            out = subprocess.run(["bash", "-c", f"set -u; role={role}\n{part}\nprintf %s \"$mcpwrap\""],
                                 stdout=subprocess.PIPE, universal_newlines=True, timeout=30).stdout
            self.assertEqual(vision_start.ASSISTANT_SH in out, has, out)
            self.assertTrue(out.startswith("w=$(herdr-mcp --wrap"))

    def test_sh_runs_it_with_the_real_herdr_task(self):
        bin_ = tempfile.mkdtemp(prefix="vision-bin-")
        self.addCleanup(shutil.rmtree, bin_, True)
        claude = os.path.join(bin_, "claude")
        with open(claude, "w") as f:
            f.write("#!/bin/sh\nif [ \"$1\" = --help ]; then cat <<'E'\n" + HELP + "E\nfi\n")
        os.chmod(claude, 0o755)
        os.symlink(os.path.join(ROOT, "mods", "tasks", "bin", "herdr-task"), os.path.join(bin_, "herdr-task"))
        store = tempfile.mkdtemp(prefix="vision-store-")
        self.addCleanup(shutil.rmtree, store, True)
        env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "HERDR_TASK_STORE": store}
        line = vision_start.ASSISTANT_SH + ' printf "%s\\n" "$@"'
        out = subprocess.run(["sh", "-c", line, "x", "claude", "--model", "opus", "hi there"], cwd=self.main, env=env,
                             stdout=subprocess.PIPE, universal_newlines=True, timeout=60).stdout.splitlines()
        self.assertEqual(out[0:2], ["claude", vision_start.FLAG])
        self.assertTrue(out[2].startswith(os.path.join(store, ".vision", "assistant") + "/"), out)
        self.assertEqual(out[3:], ["--model", "opus", "hi there"])
        with open(out[2], encoding="utf-8") as f:
            self.assertEqual(f.read(), TEXT)
        # no herdr-task there: the command as it was
        env["PATH"] = "/usr/bin:/bin"
        out = subprocess.run(["sh", "-c", line, "x", "claude", "hi"], cwd=self.main, env=env, stdout=subprocess.PIPE,
                             universal_newlines=True, timeout=60).stdout.splitlines()
        self.assertEqual(out, ["claude", "hi"])


if __name__ == "__main__":
    unittest.main()
