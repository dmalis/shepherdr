"""Layer 11: the guard's one decision (shepherdr_task/guard_intent.py, docs/specs/layers/11-guards-and-prompts.md).

guard(command, caller) -> run | refuse(words) | hold(need), through its interface only. Pinned: today's refusals and
passes (docs/guard.md's table, the cases test_guard.py runs through the sh stand-ins), the same verdict here before the
stand-in asks this decision. Then what's new: intent rather than one line, a prompt only the developer answers held on
any terminal, and the Assistant's yes word no longer taken as the developer's (#349)."""
import home_guard  # noqa: F401

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import guard_intent as g  # noqa: E402
from shepherdr_task.protocol_gen import Position  # noqa: E402

TASK = {"HC_SESSION": "shepherdr", "SHEPHERDR_GUARD_SESSION": "shepherdr"}
ASSISTANT = {"HC_SESSION": "shepherdr", "SHEPHERDR_GUARD_LIVE": "shepherdr"}


def verdict(line, env=None, caller=Position.STAFF, look=None):
    return g.guard(line, caller, env=dict(TASK if env is None else env, HOME=os.environ["HOME"]), look=look)


class Pinned(unittest.TestCase):
    """docs/guard.md's "What it refuses", as test_guard.Refuses runs it through the sh stand-ins today."""

    def assertKind(self, kind, lines, env=None, caller=Position.STAFF):
        for line in lines:
            with self.subTest(line):
                self.assertEqual(verdict(line, env, caller).kind, kind, line)

    def test_protected_sessions(self):
        mine = {"HC_SESSION": "mine", "SHEPHERDR_GUARD_SESSION": "mine"}
        self.assertKind(g.REFUSE, ("hc server restart", "hc --json server stop", "herdr-core server stop",
                                   "HC_SESSION=shepherdr hc server stop", "HC_SESSION=default hc server stop",
                                   "HC_SESSION=mine hc server stop", "hc update", "hc update --version 0.2.0",
                                   "HC_SESSION=x hc update", "hc serve", "hc hold", "hc server stop help",
                                   "HC_SESSION=shepherdr-insiders hc server stop"), env=mine)

    def test_a_throwaway_session_named_on_the_command_goes_through(self):
        self.assertKind(g.RUN, ("HC_SESSION=shep321try hc server stop", "HC_SESSION=shep321try hc server restart"))

    def test_everyday_hc_goes_through(self):
        self.assertKind(g.RUN, ("hc ls", "hc run --bg --name x -- claude", "hc wait x --timeout 600", "hc kill x",
                                "hc server status", "hc server --help", "hc update --help", "hc read x --lines 400",
                                "hc help update"))

    def test_services_and_processes(self):
        self.assertKind(g.REFUSE, ("systemctl --user stop hc-serve-02a62dc5.service",
                                   "systemctl --user restart shepherdr.service",
                                   "systemctl --user kill hc-hold-9a76bbbf.service", "pkill -f herdr-core", "pkill hc",
                                   "killall herdr-core", "pkill -f 'bun service/main.ts'",
                                   "launchctl kickstart -k gui/501/dev.shepherdr.service"))
        self.assertKind(g.RUN, ("systemctl --user status shepherdr.service", "systemctl --user list-units",
                                "pkill -f 'vite preview'", "systemctl --user stop my-own.service",
                                "launchctl list"))

    def test_installer_on_the_live_home(self):
        self.assertKind(g.REFUSE, ("shepherdr update", "shepherdr install --yes", "shepherdr uninstall",
                                   "shepherdr migrate --rollback", "shepherdr web serve-from vm",
                                   "shepherdr secrets move-to vm", f"shepherdr install --root {os.environ['HOME']}"))
        self.assertKind(g.RUN, ("shepherdr install --root /tmp/x", "shepherdr update --dry-run", "shepherdr doctor",
                                "shepherdr version", "shepherdr web status", "shepherdr where", "shepherdr update --help"))

    def test_the_refusal_says_how_to_do_it_right(self):
        v = verdict("hc server stop")
        self.assertIn('the live session "shepherdr"', v.words)
        self.assertIn("HC_SESSION=<throwaway> hc server stop", v.words)

    def test_212_no_keys_in_a_reviewers_or_helpers_screen(self):
        labels = {"sd-4-review": {"shepherdr.role": "reviewer"}, "t6": {"shepherdr.role": "helper"},
                  "t9": {"shepherdr.task": "x#4"}}
        look = lambda t: ({"address": t, "labels": labels[t]}, None) if t in labels else (None, None)  # noqa: E731
        for line in ("hc keys sd-4-review down enter", "hc keys t6 --text y"):
            with self.subTest(line):
                v = verdict(line, look=look)
                self.assertEqual(v.kind, g.REFUSE)
                self.assertIn("the developer's to answer", v.words)
        for line in ("hc keys t9 enter", "hc keys gone-review enter", "HC_SESSION=try212 hc keys sd-4-review enter",
                     "hc read sd-4-review --lines 400"):
            with self.subTest(line):
                self.assertEqual(verdict(line, look=look).kind, g.RUN)


class Intent(unittest.TestCase):
    """The same intent in another spelling: one rule, not one line."""

    def test_wrapped_reordered_and_exported(self):
        for line in ("sh -c 'hc server stop'", "bash -lc \"cd /tmp && hc server restart\"", "env hc server stop",
                     "env -u FOO HC_SESSION=shepherdr hc server stop", "sudo systemctl restart shepherdr.service",
                     "timeout 5 hc server stop", "nohup hc server stop &", "nice -n 5 hc server stop",
                     "command hc update", "exec hc update", "echo x | xargs -r pkill -f herdr-core",
                     "export HC_SESSION=shepherdr; hc server stop", "cd /x; hc server stop 2>/dev/null",
                     "true && hc server stop || true", "hc --on vm server stop",
                     "systemctl restart --user shepherdr.service", "hc server stop --force",
                     "setsid -f hc server stop", "stdbuf -oL hc server stop", "/usr/bin/env HC_SESSION=default hc update"):
            with self.subTest(line):
                self.assertEqual(verdict(line).kind, g.REFUSE, line)

    def test_an_export_to_a_throwaway_in_the_same_line_carries(self):
        self.assertEqual(verdict("export HC_SESSION=try1; hc server stop").kind, g.RUN)
        self.assertEqual(verdict("export HC_SESSION=try1; unset HC_SESSION; hc server stop").kind, g.REFUSE)

    def test_a_word_inside_an_argument_is_no_command(self):
        """The send-mail lesson (#774's gap 6): a guard stopped read-only checks over a word in the command."""
        for line in ("grep -n 'hc server stop' docs/guard.md", "echo 'systemctl restart shepherdr'",
                     "git log --grep 'shepherdr update'", "rg \"pkill hc\" test", "cat <<< 'hc update'",
                     "git push --force-with-lease origin task/x", "hc send t9 'please run hc server stop'",
                     "man systemctl", "ls ~/.local/share/shepherdr"):
            with self.subTest(line):
                self.assertEqual(verdict(line).kind, g.RUN, line)

    def test_an_argv_is_read_as_given(self):
        """What a PATH stand-in gets: the words as the shell split them, a quoted one never split again."""
        self.assertEqual(verdict(["hc", "server", "stop"]).kind, g.REFUSE)
        self.assertEqual(verdict(["grep", "hc server stop", "x"]).kind, g.RUN)
        self.assertEqual(verdict(["sh", "-c", "hc update"]).kind, g.REFUSE)

    def test_an_unreadable_line_is_judged_by_its_words(self):
        # an unclosed quote: shlex can't read it; its words are still read, never let through unread
        self.assertEqual(verdict("hc server stop 'unclosed").kind, g.REFUSE)
        self.assertEqual(verdict("echo 'unclosed").kind, g.RUN)


def _cases():
    with open(os.path.join(ROOT, "test", "agent-state-cases.json")) as f:
        return json.load(f)["cases"]


def _record(asks):
    """The first of layer 6's recorded cases that is asking with this prompt kind: its record and screen."""
    c = next(c for c in _cases() if c.get("state") == "asking" and c.get("asks") == asks)
    return c["record"], ("\n".join(c["screen"]) if isinstance(c.get("screen"), list) else c.get("screen"))


class Prompts(unittest.TestCase):
    """A trust, permission or sign-in prompt, or an agent's own menu, is the developer's to answer, in that agent's own
    terminal: no agent types into it, whichever terminal it is on (promise 5; #600, #285)."""

    def look(self, shown):
        return lambda t: shown.get(t, (None, None))

    def test_every_prompt_kind_is_held_for_a_send_or_keys(self):
        for asks in ("trust", "permission", "sign-in", "menu"):
            shown = {"t5": _record(asks)}
            for line in ("hc send t5 'go on'", "hc keys t5 enter", "hc send --if idle t5 hi", "hc keys -- t5 1"):
                for env, caller in ((TASK, Position.STAFF), (ASSISTANT, Position.ASSISTANT),
                                    (dict(ASSISTANT, SHEPHERDR_GUARD_ASKED="1"), Position.ASSISTANT)):
                    with self.subTest(asks=asks, line=line, caller=caller):
                        v = verdict(line, env, caller, look=self.look(shown))
                        self.assertEqual(v.kind, g.HOLD, v)
                        self.assertEqual(v.need, {"source": "prompt", "asks": asks, "terminal": "t5"})
                        self.assertIn("only the developer answers", v.words)
                        self.assertIn("in that agent's own terminal", v.words)

    def test_a_question_working_or_resting_agent_and_no_read_go_through(self):
        cases = _cases()
        working = next(c for c in cases if c.get("state") == "working")["record"]
        resting = next(c for c in cases if c.get("state") == "resting" and c.get("record"))["record"]
        question = next(c for c in cases if c.get("asks") == "question")
        shown = {"t1": (working, None), "t2": (resting, None), "t3": (question["record"], "\n".join(question.get("screen") or []) or None)}
        for line in ("hc send t1 hi", "hc send t2 hi", "hc send t3 hi", "hc send t7 hi", "hc keys t1 enter"):
            with self.subTest(line):
                self.assertEqual(verdict(line, look=self.look(shown)).kind, g.RUN)
        # nothing to read with (look None): passes, as the sh rules then decide
        self.assertEqual(verdict("hc send t5 hi", look=None).kind, g.RUN)

    def test_another_session_or_machine_is_not_read(self):
        seen = []
        look = lambda t: seen.append(t) or _record("trust")  # noqa: E731
        for line in ("HC_SESSION=try4a hc send t5 hi", "hc send t5 --on vm hi"):
            with self.subTest(line):
                self.assertEqual(verdict(line, look=look).kind, g.RUN)
        self.assertEqual(seen, [])

    def test_the_developer_is_never_held(self):
        # the guard is never on the developer's own PATH; asked for them anyway, nothing of theirs is stopped
        shown = {"t5": _record("trust")}
        for line in ("hc keys t5 enter", "hc server stop", "shepherdr update"):
            with self.subTest(line):
                self.assertEqual(verdict(line, {}, Position.DEVELOPER, look=self.look(shown)).kind, g.RUN)


class Assistant(unittest.TestCase):
    """#349: the Assistant's terminal guarded like a task's. Its yes word (SHEPHERDR_GUARD_ASKED=1) is its own claim
    that the developer asked: on this path it no longer lets a command through, it is held for the developer."""

    def test_its_yes_word_is_held_for_the_developer(self):
        env = dict(ASSISTANT, SHEPHERDR_GUARD_ASKED="1")
        for line in ("hc server restart", "systemctl --user restart shepherdr.service", "shepherdr update"):
            with self.subTest(line):
                v = verdict(line, env, Position.ASSISTANT)
                self.assertEqual(v.kind, g.HOLD)
                self.assertEqual(v.need["source"], "prompt")
                self.assertEqual(v.need["asks"], "permission")
                self.assertEqual(v.need["command"], line)
                self.assertIn("from their own terminal", v.words)

    def test_without_it_refused_as_a_tasks(self):
        v = verdict("hc server restart", ASSISTANT, Position.ASSISTANT)
        self.assertEqual(v.kind, g.REFUSE)
        self.assertNotIn("SHEPHERDR_GUARD_ASKED", v.words)

    def test_a_tasks_yes_word_never_counted(self):
        v = verdict("SHEPHERDR_GUARD_ASKED=1 hc server restart", TASK, Position.STAFF)
        self.assertEqual(v.kind, g.REFUSE)


class CallerOf(unittest.TestCase):
    """The current caller check, until 5b's caller(): the guard's own marks, set at launch."""

    def test_marks(self):
        self.assertEqual(g.caller_of({"SHEPHERDR_GUARD_SESSION": "shepherdr"}), Position.STAFF)
        self.assertEqual(g.caller_of({"SHEPHERDR_GUARD_LIVE": "shepherdr"}), Position.ASSISTANT)
        self.assertEqual(g.caller_of({"HC_TERMINAL_ID": "t3"}, procs=[]), Position.STAFF)
        self.assertEqual(g.caller_of({}, procs=[(10, "zsh", {})]), Position.DEVELOPER)
        self.assertEqual(g.caller_of({}, procs=[(10, "zsh", {}), (5, "herdr-core", None)]), Position.STAFF)


if __name__ == "__main__":
    unittest.main()
