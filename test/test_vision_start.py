"""The Assistant gets a long vision's text itself (dmalis/shepherdr#620): a Claude Code Assistant on a project with a
vision starts with `--append-system-prompt-file <a fresh copy>`, its session note then carries no vision text.

Covered: the argv a start gets (the flag and its file, holding the text; only the path in the argv), without a vision,
with the plugin or the project's own switch off, a CLI without the flag, Codex, the person's own file flag; a resume
(the old copy replaced, the snapshot switch only when the copy changed, a copy that is gone); the restart parsers keeping
the flag with its value (revive.py here, core/agents.js in core/vision-start.test.js); the session note (no text, the
"changed since" line); Settings' words; the start's sh line, equal in its three places and run for real by sh."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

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
        self.patch(vision_start, "copy_for", lambda *a: (_ for _ in ()).throw(OSError("full")))
        self.assertEqual(self.start(["claude"]), ["claude"])


class Resume(Base):
    def test_a_resume_gets_a_fresh_copy_and_the_snapshot_switch_only_when_it_changed(self):
        first = self.start(["claude", "--model", "opus"])
        old = self.ours(first)
        # the restart parsers keep the flag with its value (revive.base_argv), then it resumes
        kind, base = revive.base_argv([*first, "--resume", "abc"])
        self.assertEqual(base, first)
        again = self.start(revive.resume_argv(kind, base, "abc"))
        self.assertEqual(again.count(vision_start.FLAG), 1)
        self.assertEqual(self.ours(again), old)
        self.assertNotIn(vision_start.SNAPSHOT, again)   # the recorded prompt already has this text
        self.put(self.main, "VISION.md", TEXT + "One more line.\n")
        changed = self.start(revive.resume_argv(kind, base, "abc"))
        p = self.ours(changed)
        self.assertNotEqual(p, old)
        i = changed.index(vision_start.FLAG)
        self.assertEqual(changed[i + 2:i + 4], [vision_start.SNAPSHOT, "off"])
        self.assertEqual(changed[-2:], ["--resume", "abc"])
        with open(p, encoding="utf-8") as f:
            self.assertTrue(f.read().endswith("One more line.\n"))
        # resumed once more: the switch it had is replaced, never doubled
        twice = self.start(changed)
        self.assertEqual((twice.count(vision_start.FLAG), twice.count(vision_start.SNAPSHOT)), (1, 0))

    def test_a_session_from_before_this_gets_it_with_the_switch(self):
        argv = self.start(["claude", "--resume", "abc"])
        self.assertIn(vision_start.SNAPSHOT, argv)

    def test_a_copy_that_is_gone_is_written_again(self):
        first = self.start(["claude"])
        os.remove(self.ours(first))
        again = self.start([*first, "--resume", "abc"])
        self.assertTrue(os.path.isfile(self.ours(again)))

    def test_the_flag_is_dropped_once_there_is_nothing_to_give(self):
        first = self.start(["claude", "--model", "opus"])
        self.off()
        self.assertEqual(self.start([*first, "--resume", "abc"]), ["claude", "--model", "opus", "--resume", "abc"])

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
        self.put(self.main, "VISION.md", TEXT + "Changed.\n")
        note = self.note(k)
        self.assertNotIn("kiwi-orchard-7", note)
        self.assertIn("This space's project vision (VISION.md) changed since this session started: your instructions "
                      f"have the earlier copy. Run `herdr-task vision --folder {self.main}` to read the new one", note)

    def test_without_the_flag_it_is_today_s_note(self):
        k = {"labels": {"herdr.role": "coordinator", "herdr.space": "sp1"}, "foreground": {"argv": ["claude"]}}
        self.assertIn("too long for this note", self.note(k))


class Settings(Base):
    def test_it_says_how_the_assistant_gets_it(self):
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "instructions")
        self.use({"everywhere": {"coordinator": {"agent": "codex"}}})
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "command")
        self.use({})
        self.help = ""
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", TEXT), "command")
        self.assertEqual(vision.assistant_gets(self.main, "VISION.md", test_project_vision.PLAIN), "note")


class Shell(Base):
    def test_its_line_is_the_same_in_its_three_places(self):
        with open(os.path.join(ROOT, "core", "vision-start.js")) as f:
            js = re.search(r"VISION_START = '(.+)';\n", f.read()).group(1)
        with open(os.path.join(ROOT, "service", "restart.sh")) as f:
            sh = re.search(r"\[ \"\$role\" = coordinator \] && mcpwrap\+=' (.+)'\n", f.read()).group(1)
        self.assertEqual(js, vision_start.ASSISTANT_SH)
        self.assertEqual(sh, vision_start.ASSISTANT_SH)
        with open(os.path.join(ROOT, "service", "spaces.ts")) as f:   # the service's fresh start: Assistants only
            self.assertIn('name === "assistant" ? withVision(startCommand(cmd)) : startCommand(cmd)', f.read())
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "herdr_task", "revive.py")) as f:   # herdr-task's restart
            self.assertIn("argv = with_vision(argv, cwd, space_of(k))", f.read())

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
