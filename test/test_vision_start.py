"""The Assistant gets a long vision's text itself (dmalis/shepherdr#620): a Claude Code Assistant on a project with a
vision starts with `--append-system-prompt-file <a fresh copy>`, its session note then carries no vision text.

Covered: the argv a start gets (the flag and its file, holding the text; only the path in the argv), without a vision,
with the plugin or the project's own switch off, a CLI without the flag, Codex, the person's own file flag; a resume
(a fresh copy by the flag alone, only Shepherdr's exact pair replaced, a CLI put back without the flag, a copy that is
gone); the restart parsers keeping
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

from shepherdr_task import revive, vision, vision_start  # noqa: E402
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
        argv = self.start(["sh", "-c", "x", "shepherdr-guard", "/usr/bin/claude", "--add-dir", "/a"])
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
    def test_every_resume_gets_a_fresh_copy_by_the_flag_alone(self):
        first = self.start(["claude", "--model", "opus"])
        old = self.ours(first)
        # the restart parsers keep the flag with its value (revive.base_argv), then it resumes
        kind, base = revive.base_argv([*first, "--resume", "abc"])
        self.assertEqual(base, first)
        again = self.start(revive.resume_argv(kind, base, "abc"))
        self.assertEqual(again, [*first, "--resume", "abc"])
        self.put(self.main, "VISION.md", TEXT + "One more line.\n")
        changed = self.start(revive.resume_argv(*revive.base_argv(again), "abc"))
        p = self.ours(changed)
        self.assertNotEqual(p, old)
        self.assertEqual(changed, ["claude", vision_start.FLAG, p, "--model", "opus", "--resume", "abc"])
        with open(p, encoding="utf-8") as f:
            self.assertTrue(f.read().endswith("One more line.\n"))
        # resumed again and again, or a fresh conversation from that argv (restart.sh's handoff): one flag of ours
        twice = self.start(revive.resume_argv(*revive.base_argv(changed), "abc"))
        self.assertEqual(self.start(revive.resume_argv(*revive.base_argv(twice), "abc")), changed)
        self.assertEqual(self.start(revive.base_argv(twice)[1]), ["claude", vision_start.FLAG, p, "--model", "opus"])
        # nothing but our flag is ever added: no snapshot switch
        self.assertFalse(any("snapshot" in a for a in changed))

    def test_the_flag_is_dropped_once_there_is_nothing_to_give(self):
        first = self.start(["claude", "--model", "opus"])
        self.off()
        self.assertEqual(self.start([*first, "--resume", "abc"]), ["claude", "--model", "opus", "--resume", "abc"])
        self.use({})
        self.assertEqual(self.start([*first, "--resume", "abc"])[1], vision_start.FLAG)

    def test_a_cli_put_back_without_the_flag_with_a_model_change_drops_ours(self):
        # Codex's repro: the web's model switch rebuilds the argv (core/agents.js argvFor keeps our pair), the sh line
        # then runs on a Claude Code whose --help doesn't list the flag
        first = self.start(["claude", "--model", "opus"])
        self.help = "  --append-system-prompt <prompt>  Add text\n"
        rebuilt = [*first[:3], "--model", "sonnet", "--resume", "abc"]
        self.assertEqual(self.start(rebuilt), ["claude", "--model", "sonnet", "--resume", "abc"])

    def test_only_the_exact_pair_is_shepherdr_s(self):
        p = self.ours(self.start(["claude"]))
        # the person's own words stay wherever they are: the `=` form, a file elsewhere, another name in our folder
        other = os.path.join(self.files, "notes.md")
        for own in (["claude", f"{vision_start.FLAG}={p}"], ["claude", vision_start.FLAG, "/somewhere/mine.md"],
                    ["claude", vision_start.FLAG, other]):
            self.assertEqual(self.start(own), own)
        # a snapshot switch of the person's own is never taken, in this conversation or another, with or without a vision
        own = ["claude", "--system-prompt-snapshot", "off", "--model", "opus"]
        for _ in range(2):
            self.assertEqual(self.start([*own, "--resume", "abc"])[3:], [*own[1:], "--resume", "abc"])
            self.assertEqual(self.start([*own, "--resume", "xyz"])[3:], [*own[1:], "--resume", "xyz"])
            self.off()
            self.assertEqual(self.start([*own, "--resume", "abc"]), [*own, "--resume", "abc"])
            self.use({})

    def test_a_copy_that_is_gone_is_written_again(self):
        first = self.start(["claude"])
        os.remove(self.ours(first))
        again = self.start([*first, "--resume", "abc"])
        self.assertTrue(os.path.isfile(self.ours(again)))

    def test_a_copy_that_cannot_be_written_on_a_resume_drops_the_flag(self):
        first = self.start(["claude"])
        self.patch(vision_start, "copy_for", lambda *a: (_ for _ in ()).throw(OSError("read-only")))
        self.assertEqual(self.start([*first, "--resume", "abc"]), ["claude", "--resume", "abc"])

    def test_revive_keeps_a_file_flag_and_its_value_together(self):
        kind, out = revive.base_argv(["claude", vision_start.FLAG, "/x/y.md", "--resume", "abc", "hello"])
        self.assertEqual(out, ["claude", vision_start.FLAG, "/x/y.md"])


class Note(Base):
    def note(self, k):
        from shepherdr_task import assistant_settings as a
        self.patch(a, "hc_json", lambda *x: k)
        self.patch(a, "run", lambda *x, **y: None)
        self.patch(a, "space_folder", lambda space, d=None: self.main)
        return a.session_note("t1")

    def test_with_the_flag_the_note_has_no_text_and_says_when_it_changed(self):
        argv = self.start(["claude"])
        k = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "argv": ["sh", "-c", "…"],
             "foreground": {"argv": argv}}
        note = self.note(k)
        self.assertNotIn("kiwi-orchard-7", note)
        self.assertNotIn("too long for this note", note)
        self.assertIn("This space's project vision (VISION.md) is in your instructions", note)
        # no "read it before you shape work" for what it already has; another project's still by command
        self.assertNotIn(vision.HOW, note)
        self.assertIn(vision_start.HOW_GIVEN, note)
        self.assertNotIn(f"shepherdr-task vision --folder {self.main}", note)
        self.put(self.main, "VISION.md", TEXT + "Changed.\n")
        note = self.note(k)
        self.assertNotIn("kiwi-orchard-7", note)
        self.assertIn("This space's project vision (VISION.md) changed since this session started: your instructions "
                      f"have the earlier copy. Run `shepherdr-task vision --folder {self.main}` to read the new one", note)

    def test_without_the_flag_it_is_today_s_note(self):
        k = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "foreground": {"argv": ["claude"]}}
        self.assertIn("too long for this note", self.note(k))
        # the launch line still has an earlier start's words: the agent's own argv says what it got
        first = self.start(["claude"])
        k = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "argv": ["sh", "-c", "…", "x", *first],
             "foreground": {"argv": ["claude", "--resume", "abc"]}}
        self.assertEqual(vision_start.started_with(k), (None, False))
        self.assertIn("too long for this note", self.note(k))
        self.assertEqual(vision_start.started_with({"argv": first}), (self.ours(first), True))   # no foreground: the launch's

    def test_a_resume_that_may_reuse_its_recorded_prompt_gets_the_command(self):
        # a resumed conversation keeps the prompt it recorded first until it compacts: it may hold an earlier copy
        argv = self.start(["claude", "--resume", "abc"])
        k = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "foreground": {"argv": argv}}
        self.assertEqual(vision_start.started_with(k), (self.ours(argv), False))
        note = self.note(k)
        self.assertNotIn("kiwi-orchard-7", note)
        self.assertIn("this resumed conversation may use an earlier copy it recorded. Run "
                      f"`shepherdr-task vision --folder {self.main}` to read the current one", note)
        for words in (["--continue"], ["-r", "abc"], ["--resume=abc"]):
            self.assertFalse(vision_start.started_with({"foreground": {"argv": self.start(["claude", *words])}})[1])
        # Codex's repro: after `--`, words are the first message, never a resume
        fresh = self.start(["claude", "--", "--resume=abc"])
        self.assertEqual(vision_start.started_with({"foreground": {"argv": fresh}}), (self.ours(fresh), True))


class Settings(Base):
    def setUp(self):
        super().setUp()
        self.patch(vision_start, "installed", lambda prog: f"/bin/{prog}")
        p = mock.patch.dict(os.environ, {vision_start.PICKS_ENV: "{}"})   # the service's look: no chat picks
        p.start()
        self.addCleanup(p.stop)

    def gets(self, text=TEXT, space="sp1"):
        return vision.assistant_gets(self.main, "VISION.md", text, space)

    def test_it_says_how_the_assistant_gets_it(self):
        self.assertEqual(self.gets(), "instructions")
        self.use({"everywhere": {"coordinator": {"agent": "codex"}}})
        self.assertEqual(self.gets(), "command")
        self.patch(vision_start, "installed", lambda prog: None if prog == "codex" else f"/bin/{prog}")
        self.assertEqual(self.gets(), "instructions")   # starts the template's
        self.use({})
        self.help = ""
        self.assertEqual(self.gets(), "command")
        self.assertEqual(self.gets(test_project_vision.PLAIN), "note")

    def test_a_pick_not_known_for_sure_is_said_by_agent(self):
        # no space of this machine on the project, or a look the service passed no picks to (another machine's): the
        # chat may have picked either agent, so Settings says both ways, never a guess
        self.assertEqual(self.gets(space=None), "instructions_or_command")
        self.assertEqual(self.gets(test_project_vision.PLAIN, space=None), "instructions_or_note")
        os.environ.pop(vision_start.PICKS_ENV)
        self.assertEqual(self.gets(), "instructions_or_command")
        self.use({"everywhere": {"coordinator": {"agent": "codex"}}})
        self.assertEqual(self.gets(), "instructions_or_command")
        self.help = ""   # a Claude Code without the flag: both by the note's way
        self.assertEqual(self.gets(), "command")

    def test_a_pick_in_the_space_s_chat_comes_first(self):
        # the service starts the agent picked in a space's chat before its first message (service/main.ts
        # assistantPick, core/agents.js CHOICE_KEY), kept in its own "shepherdr" document (service/store.ts DOC); its
        # look passes them (service/vision.ts chatPicks), and nothing else is read for them
        os.environ[vision_start.PICKS_ENV] = json.dumps({"sp1": "codex", "sp3": "other"})
        self.assertEqual(self.gets(space="sp1"), "command")
        self.assertEqual(self.gets(space="sp2"), "instructions")   # none picked there: Settings' pick
        self.assertEqual(self.gets(space="sp3"), "instructions")
        os.environ[vision_start.PICKS_ENV] = "not json"
        self.assertEqual(self.gets(space="sp1"), "instructions_or_command")
        with open(os.path.join(ROOT, "service", "store.ts")) as f:
            self.assertIn('export const DOC = "shepherdr";', f.read())
        with open(os.path.join(ROOT, "service", "main.ts")) as f:
            src = f.read()
        self.assertIn("compat.assistantPick = (space) => choiceOf(model.value(CHOICE_KEY), space) ?? settings.role(space, \"coordinator\");", src)
        self.assertIn("picks: chatPicks(model.value(CHOICE_KEY))", src)
        with open(os.path.join(ROOT, "service", "vision.ts")) as f:
            self.assertIn(f"{vision_start.PICKS_ENV}: JSON.stringify(opts.picks)", f.read())

    def test_each_space_is_said_by_its_name_when_they_differ(self):
        from shepherdr_task import launch
        spaces = [{"id": "sp1", "folder": self.main, "name": "shop"}, {"id": "sp2", "folder": self.main, "name": "shop-2"},
                  {"id": "sp3", "folder": tempfile.gettempdir(), "name": "elsewhere"}]
        self.patch(launch, "core_spaces", lambda: spaces)
        self.use({"spaces": {"sp1": {"coordinator": {"agent": "codex"}}, "sp3": {"coordinator": {"agent": "codex"}}}})
        self.assertEqual(self.gets(space="sp1"), "command")
        self.assertEqual(vision.assistant_ways(self.main, "VISION.md", TEXT),
                         ("instructions_or_command", [{"way": "command", "spaces": ["shop"]}, {"way": "instructions", "spaces": ["shop-2"]}]))
        # its only space here has its own: that space's way, not the shared settings'
        del spaces[1]
        self.assertEqual(vision.assistant_ways(self.main, "VISION.md", TEXT), ("command", []))
        # no space here: its chat pick can't be known, so by agent
        self.patch(launch, "core_spaces", lambda: [])
        self.assertEqual(vision.assistant_ways(self.main, "VISION.md", TEXT), ("instructions_or_command", []))
        # a look the service passed no picks to (another machine's): by agent too, in one line
        os.environ.pop(vision_start.PICKS_ENV)
        self.patch(launch, "core_spaces", lambda: spaces)
        self.assertEqual(vision.assistant_ways(self.main, "VISION.md", TEXT), ("instructions_or_command", []))

    def test_as_the_start_decides(self):
        from shepherdr_task import settings
        d = tempfile.mkdtemp(prefix="vision-templates-")
        self.addCleanup(shutil.rmtree, d, True)
        self.patch(settings, "TEMPLATES", d)
        with open(os.path.join(d, "assistant.md"), "w") as f:
            f.write(f"---\nname: assistant\ncommand: claude {vision_start.FLAG} /mine.md\n---\nYou are Shepherdr.\n")
        self.assertEqual(self.gets(), "command")   # its own file: the note's way
        self.use({"everywhere": {"coordinator": {"argv": ["claude", "--append-system-prompt", "Be brief."]}}})
        self.patch(vision_start, "version_of", lambda prog="claude": (2, 1, 270))
        self.assertEqual(self.gets(), "command")
        self.assertEqual(self.gets(space=None), "command")   # by agent too: Settings' Claude command decides Claude's way
        self.patch(vision_start, "version_of", lambda prog="claude": (2, 1, 300))
        self.assertEqual(self.gets(), "instructions")


def ours_out(out, at):
    """A started Assistant's argv without the --settings its start gives it right after its claude word (at): its
    question hook's day (dmalis/shepherdr#670, launch.assistant_ask_wait), checked here. What chats start without
    (dmalis/shepherdr#1147) has its own tests (test_task_starts_without.py): left out here."""
    from shepherdr_task import launch
    assert out[at] == "--settings", out
    st = json.loads(out[at + 1])
    st.pop("skillOverrides", None)
    st.pop("env", None)
    st.get("hooks", {}).pop("UserPromptSubmit", None)   # chats' held news (#1143): test_chat_wakes.py
    assert st == {"hooks": {"PermissionRequest": [{"hooks": [
        {"type": "command", "command": launch.ASK_WAIT_COMMAND, "timeout": launch.CLAUDE_ASK_TIMEOUT}]}]}}, st
    return out[:at] + out[at + 2:]


class Stock(Base):
    """revive's start of the stock assistant template (no conversation to resume) runs the same line."""

    def setUp(self):
        super().setUp()
        from shepherdr_task import settings
        self.dir = tempfile.mkdtemp(prefix="vision-templates-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.patch(settings, "TEMPLATES", self.dir)

    def template(self, command):
        with open(os.path.join(self.dir, "assistant.md"), "w") as f:
            f.write(f"---\nname: assistant\ndescription: d\ncommand: {command}\n---\nYou are Shepherdr.\n")

    def test_a_one_off_copy_runs_the_line_then_goes(self):
        self.template("claude")
        one, done = vision_start.stock_start("assistant", self.main)
        self.assertTrue(one.startswith("shepherdr-assistant-"))
        with open(os.path.join(self.dir, f"{one}.md")) as f:
            src = f.read()
        self.assertIn(f"name: {one}\n", src)
        from shepherdr_task import guard, launch
        # the service's start line (core/clean-env.js wrappedCommand) with the vision's line before it execs
        self.assertIn(f"\ncommand: {launch.CLEAN_ENV} {vision_start.AGENT_PATH} {guard.GUARD_SH} set -- claude; "
                      f'{vision_start.MCP_WRAP} {vision_start.ASSISTANT_SH} exec "$@"\n', src)
        self.assertTrue(src.endswith("---\nYou are Shepherdr.\n"))   # the template's own words
        done()
        self.assertEqual(os.listdir(self.dir), ["assistant.md"])

    def test_its_command_runs_for_real_on_a_bare_path(self):
        # a linked machine's holder has only /usr/bin:/bin: shepherdr-task and claude are found in ~/.local/bin, the guard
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
                    "printf 'guard=%s\\n' \"${SHEPHERDR_GUARD_LIVE:-}\"; printf '%s\\n' \"$@\"\n")
        os.chmod(os.path.join(b, "claude"), 0o755)
        os.symlink(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task"), os.path.join(b, "shepherdr-task"))
        store = os.path.join(home, "store")
        env = {"PATH": "/usr/bin:/bin", "HOME": home, "SHEPHERDR_TASK_STORE": store, "HC_SESSION": "vision-test"}
        out = subprocess.run(["sh", "-c", cmd], cwd=self.main, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, universal_newlines=True, timeout=60).stdout.splitlines()
        self.assertEqual(out[0], "guard=vision-test", out)
        out = ours_out(out, 1)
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
        k = {"address": "t1", "labels": {"shepherdr.role": "coordinator"}, "cwd": self.main, "foreground": {"argv": ["zsh"]}}
        self.patch(revive, "hc_json", lambda *a: k)
        self.patch(revive, "front", lambda k: "shell")
        self.patch(revive, "RESTARTS", os.path.join(self.dir, "restarts.json.tmp"))
        revive.restart_assistant(k, "hello")
        argv, there = next((a, d) for a, d in ran if a[:2] == ["hc", "run"])
        self.assertEqual(argv[-1], "hello")
        self.assertTrue(argv[-2].startswith("shepherdr-assistant-"), argv)
        self.assertIn(f"{argv[-2]}.md", there)   # there while hc starts it
        self.assertEqual(sorted(x for x in os.listdir(self.dir) if x.endswith(".md")), ["assistant.md"])


    def test_revive_resumes_an_assistant_with_its_question_hook_day(self):
        # dmalis/shepherdr#670's review: an Assistant started before its launch hook, resumed from its saved argv
        # by revive, waits a day on its question as a fresh one does; its own settings kept
        ran = []
        self.patch(revive, "run", lambda argv, **kw: ran.append(argv) or subprocess.CompletedProcess(argv, 1, "", ""))
        rec = {"kind": "claude", "session": "S1", "argv": ["claude", "--model", "opus", "--settings", '{"fastMode": true}'],
               "cwd": self.main}
        k = {"address": "t1", "labels": {"shepherdr.role": "coordinator", revive.LABEL: json.dumps(rec)}, "cwd": self.main,
             "foreground": {"argv": ["zsh"]}}
        self.patch(revive, "hc_json", lambda *a: k)
        self.patch(revive, "front", lambda k: "shell")
        self.patch(revive, "RESTARTS", os.path.join(self.dir, "restarts.json.tmp"))
        revive.restart_assistant(k, None)
        argv = next(a for a in ran if a[:2] == ["hc", "run"])
        st = json.loads(argv[argv.index("--settings") + 1])
        from shepherdr_task import launch
        self.assertTrue(st["fastMode"])
        self.assertEqual(st["hooks"]["PermissionRequest"], [{"hooks": [
            {"type": "command", "command": launch.ASK_WAIT_COMMAND, "timeout": 86400}]}])
        self.assertEqual(argv[-2:], ["--resume", "S1"])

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
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "revive.py")) as f:   # shepherdr-task's restart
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
            self.assertTrue(out.startswith("w=$(shepherdr-mcp --wrap"))

    def test_sh_runs_it_with_the_real_herdr_task(self):
        bin_ = tempfile.mkdtemp(prefix="vision-bin-")
        self.addCleanup(shutil.rmtree, bin_, True)
        claude = os.path.join(bin_, "claude")
        with open(claude, "w") as f:
            f.write("#!/bin/sh\nif [ \"$1\" = --help ]; then cat <<'E'\n" + HELP + "E\nfi\n")
        os.chmod(claude, 0o755)
        os.symlink(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task"), os.path.join(bin_, "shepherdr-task"))
        store = tempfile.mkdtemp(prefix="vision-store-")
        self.addCleanup(shutil.rmtree, store, True)
        env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "SHEPHERDR_TASK_STORE": store}
        line = vision_start.ASSISTANT_SH + ' printf "%s\\n" "$@"'
        out = subprocess.run(["sh", "-c", line, "x", "claude", "--model", "opus", "hi there"], cwd=self.main, env=env,
                             stdout=subprocess.PIPE, universal_newlines=True, timeout=60).stdout.splitlines()
        out = ours_out(out, 1)
        self.assertEqual(out[0:2], ["claude", vision_start.FLAG])
        self.assertTrue(out[2].startswith(os.path.join(store, ".vision", "assistant") + "/"), out)
        self.assertEqual(out[3:], ["--model", "opus", "hi there"])
        with open(out[2], encoding="utf-8") as f:
            self.assertEqual(f.read(), TEXT)
        # no shepherdr-task there: the command as it was
        env["PATH"] = "/usr/bin:/bin"
        out = subprocess.run(["sh", "-c", line, "x", "claude", "hi"], cwd=self.main, env=env, stdout=subprocess.PIPE,
                             universal_newlines=True, timeout=60).stdout.splitlines()
        self.assertEqual(out, ["claude", "hi"])


if __name__ == "__main__":
    unittest.main()
