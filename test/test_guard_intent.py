"""Layer 11: the guard's one decision (shepherdr_task/guard_intent.py, docs/specs/layers/11-guards-and-prompts.md).

guard(command, caller) -> run | refuse(words) | hold(need), through its interface only. Pinned: today's refusals and
passes (docs/guard.md's table, the cases test_guard.py runs through the sh stand-ins), the same verdict here before the
stand-in asks this decision. Then what's new: intent rather than one line, a prompt only the developer answers held on
any terminal, and the Assistant's yes word no longer taken as the developer's (#349)."""
import home_guard  # noqa: F401

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import base, guard_intent as g, need_rows, needs_rule  # noqa: E402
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
        look = lambda t, _s: ({"address": t, "labels": labels[t]}, None) if t in labels else (None, None)  # noqa: E731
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
        return lambda t, _s: shown.get(t, (None, None))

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
        look = lambda t, _s: seen.append(t) or _record("trust")  # noqa: E731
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


class SendsDestination(unittest.TestCase):
    """Only the terminal a send or keys goes to is read: its text and key names are never taken for another terminal.
    t5 is at a trust prompt, t1 is not."""

    def assertRead(self, kind, read, commands):
        for command in commands:
            seen = []
            look = lambda t, _s: seen.append(t) or (_record("trust") if t == "t5" else (None, None))  # noqa: E731
            with self.subTest(command):
                self.assertEqual((verdict(command, look=look).kind, seen), (kind, read))

    def test_text_that_looks_like_a_terminal_is_not_read(self):
        self.assertRead(g.RUN, ["t1"], (
            "hc send t1 t5", ["hc", "send", "t1", "t5"], "hc send --if idle --timeout=9 t1 t5", "hc send --wait t1 t5",
            "hc send -- t1 t5", "hc send t1 -- t5", "hc keys t1 t5", "hc keys -- t1 t5"))
        self.assertRead(g.RUN, ["t1"], ('hc send t1 -- "t5 hello"', ["hc", "send", "t1", "--", "t5 hello"]))

    def test_the_destination_is_read_however_the_send_is_written(self):
        self.assertRead(g.HOLD, ["t5"], (
            "hc send t5 t1", "hc send --if idle t5 t1", "hc send --if=idle --timeout 5 --force --json --wait t5 t1",
            "hc send -- t5 t1", "hc send t5 -- --on", "hc send t5 -- --help"))

    def test_past_an_option_hc_does_not_know_the_next_word_is_read_too(self):
        """dmalis/shepherdr#495: that option may take a value, so the destination may be the second word."""
        self.assertRead(g.HOLD, ["x", "t5"], ("hc send --soon x t5 hi",))

    def test_another_machine_is_not_read(self):
        self.assertRead(g.RUN, [], ("hc send --on vm t5 hi", "hc send t5 --on=vm hi", "hc --on vm send t5 hi",
                                    "hc --on=vm keys t5 enter"))

    def test_help(self):
        self.assertRead(g.RUN, [], ("hc send --help", "hc send -h", "hc keys --help", "hc help send"))
        # with a terminal named, a help word is no way past its prompt (#495)
        self.assertRead(g.HOLD, ["t5"], ("hc send t5 help", "hc send t5 --help", "hc keys -h t5 enter"))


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
    """The guard's own marks, set at launch, then 5b's caller() (11b): an Assistant's terminal is the Assistant, the
    developer's own shell the developer, anything else staff."""

    def test_marks(self):
        self.assertEqual(g.caller_of({"SHEPHERDR_GUARD_SESSION": "shepherdr"}), Position.STAFF)
        self.assertEqual(g.caller_of({"SHEPHERDR_GUARD_LIVE": "shepherdr"}), Position.ASSISTANT)
        self.assertEqual(g.caller_of({"HC_TERMINAL_ID": "t3"}, procs=[]), Position.STAFF)
        self.assertEqual(g.caller_of({}, procs=[(10, "zsh", {})]), Position.DEVELOPER)
        self.assertEqual(g.caller_of({}, procs=[(10, "zsh", {}), (5, "herdr-core", None)]), Position.STAFF)

    def test_unmarked_it_asks_caller(self):
        """An Assistant started with no guard mark (an older launch) is still known by its terminal's record."""
        procs = [(10, "zsh", {"HC_TERMINAL_ID": "t1"}), (9, "claude", {"HC_TERMINAL_ID": "t1"}), (5, "herdr-core", None)]
        for labels, want in (({"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1"}, Position.ASSISTANT),
                             ({"shepherdr.role": "worker", "shepherdr.task": "x#1"}, Position.STAFF), ({}, Position.STAFF)):
            with self.subTest(labels), mock.patch("shepherdr_task.caller._terminal", lambda t, lb=labels: {"pid": 9, "labels": lb}):
                self.assertEqual(g.caller_of({}, procs=procs), want)


def _guard(words, env, look=None, storage=None, caller=None, who="", folder=None):
    """`shepherdr-task _guard <words…>` in-process: (exit code, stderr). who: 5b's caller() for the row; folder: the
    agent's own (its cwd, by default)."""
    err = io.StringIO()
    with mock.patch("sys.stderr", err):
        code = g.cmd_guard(words, env=dict(env, HOME=os.environ["HOME"]), look=look, storage=storage, caller=caller,
                           who=who, **({"folder": folder} if folder else {}))
    return code, err.getvalue()


class HeldAsk(unittest.TestCase):
    """11b: a command only the developer may run, held, is a durable need (layer 7's rows) the developer alone may
    settle (source prompt: the Needs rule's row 1, may_settle), saying which agent asks, why, and a recommendation."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.storage = need_rows.NeedsFile(self.tmp)
        self.env = dict(ASSISTANT, SHEPHERDR_GUARD_ASKED="1", HC_TERMINAL_ID="t-asst")

    def rows(self):
        return need_rows.open_needs(self.storage)

    def test_a_held_command_is_the_developers_need(self):
        code, err = _guard(["hc", "server", "restart"], self.env, storage=self.storage)
        self.assertEqual(code, 77)
        self.assertIn("Shepherdr held:", err)
        [row] = self.rows()
        self.assertEqual((row["source"], row["terminal"], row["command"]), ("prompt", "t-asst", "hc server restart"))
        self.assertTrue(row["id"].startswith("prompt:t-asst:"), row["id"])
        self.assertIn("hc server restart", row["why"])
        self.assertIn("Recommended: run it only if you asked for exactly this", row["body"])
        need = {"source": row["source"], "space": "sp1"}
        self.assertEqual(needs_rule.may_settle(need, {"position": Position.ASSISTANT, "space": "sp1"}, {})["because"], "developer-only")
        self.assertTrue(needs_rule.may_settle(need, {"position": Position.DEVELOPER}, {})["may"])

    def test_held_again_is_the_same_need_counted(self):
        for _ in range(2):
            self.assertEqual(_guard(["hc", "server", "restart"], self.env, storage=self.storage)[0], 77)
        [row] = self.rows()
        self.assertEqual(row["count"], 2)
        self.assertEqual(_guard(["shepherdr", "update"], self.env, storage=self.storage)[0], 77)
        self.assertEqual(len(self.rows()), 2, "another command is another need")

    def test_the_row_keeps_whose_it_is_after_its_terminal_goes(self):
        """Review round 1: an Assistant's ask keeps its space, a task agent's its task, so the card stays when the
        terminal and its chat are gone (an Assistant restarted)."""
        self.assertEqual(_guard(["hc", "server", "restart"], self.env, storage=self.storage, who="assistant:sp1")[0], 77)
        self.assertEqual(_guard(["shepherdr", "update"], dict(self.env, HC_TERMINAL_ID="t-w"), storage=self.storage,
                                who="worker:SD-9")[0], 77)
        got = {r["terminal"]: (r.get("space"), r.get("task"), r.get("role")) for r in self.rows()}
        self.assertEqual(got, {"t-asst": ("sp1", None, "coordinator"), "t-w": (None, "SD-9", None)})

    def test_the_row_keeps_the_session_and_folder_it_was_run_in(self):
        """Layer 11c: Copy command runs it where the agent meant it, never in the session the developer's own terminal
        happens to name: the row keeps the caller's session (none: hc's `default`) and its folder."""
        env = dict(self.env, HC_SESSION="shepherdr-insiders")
        self.assertEqual(_guard(["hc", "server", "restart"], env, storage=self.storage, folder="/w/shop")[0], 77)
        self.assertEqual(_guard(["shepherdr", "update"], {k: v for k, v in self.env.items() if k != "HC_SESSION"},
                                storage=self.storage, folder="/w/blog")[0], 77)
        got = {r["command"]: (r.get("session"), r.get("folder"), r.get("cut")) for r in self.rows()}
        self.assertEqual(got, {"hc server restart": ("shepherdr-insiders", "/w/shop", None), "shepherdr update": ("default", "/w/blog", None)})

    def test_the_same_command_held_in_another_session_or_folder_is_another_question(self):
        """Review round 1 of 11c: a row's id names its session and folder too, so a second hold elsewhere never
        overwrites the first (each Copy command runs where its own was held); a retry in the same place counts once more."""
        for session, folder in (("shepherdr", "/w/a"), ("default", "/w/b"), ("shepherdr", "/w/b"), ("shepherdr", "/w/a")):
            self.assertEqual(_guard(["hc", "server", "restart"], dict(self.env, HC_SESSION=session), storage=self.storage,
                                    folder=folder)[0], 77)
        got = sorted((r["session"], r["folder"], r["count"]) for r in self.rows())
        self.assertEqual(got, [("default", "/w/b", 1), ("shepherdr", "/w/a", 2), ("shepherdr", "/w/b", 1)])

    def test_a_command_too_long_to_keep_says_it_was_cut(self):
        """Layer 11c: the row keeps the command whole up to its bound; past it, what is kept says it was cut, so nothing
        offers a part of it to run."""
        long = "hc server restart " + "x" * (g.HELD_COMMAND_MAX + 50)
        self.assertEqual(_guard(["sh", "-c", long], self.env, storage=self.storage, folder="/w")[0], 77)
        [row] = self.rows()
        self.assertEqual((len(row["command"]), row.get("cut")), (g.HELD_COMMAND_MAX, True))
        self.assertIn("hc server restart xxx", row["command"])

    def test_a_row_that_couldnt_be_saved_is_said_to_the_agent(self):
        """Review round 1: still held, and the agent is told the developer wasn't, so it relays the ask itself."""
        broken = mock.Mock(edit=mock.Mock(side_effect=OSError(30, "Read-only file system")))
        code, err = _guard(["hc", "server", "restart"], self.env, storage=broken)
        self.assertEqual(code, 77)
        self.assertIn("Shepherdr held:", err)
        self.assertIn("couldn't put it under Needs you (Read-only file system)", err)
        self.assertIn("tell the developer yourself", err)
        code, err = _guard(["hc", "server", "restart"], self.env, storage=self.storage)
        self.assertIn("It waits under Needs you", err)

    def test_a_prompt_on_screen_a_refusal_or_a_run_raise_nothing(self):
        shown = {"t5": _record("trust")}
        self.assertEqual(_guard(["hc", "send", "t5", "go"], self.env, look=lambda t, _s: shown.get(t, (None, None)),
                                storage=self.storage)[0], 77)
        self.assertEqual(_guard(["hc", "server", "restart"], TASK, storage=self.storage)[0], 77)
        self.assertEqual(_guard(["hc", "ls"], self.env, storage=self.storage)[0], 0)
        self.assertEqual(self.rows(), [], "a prompt on screen is its own need; a refusal and a run ask nothing")


class KillAndCopy(unittest.TestCase):
    """11b: a kill by number and a copy over the live install are the table's too, so with the switch on the
    Assistant's yes word no longer lets them through (review round 1 of layer 11)."""

    PS = {101: ("herdr-core", "herdr-core server --session shepherdr"), 102: ("bun", "bun /h/.local/share/shepherdr/service/main.ts"),
          103: ("python3", "python3 /h/.local/bin/shepherdr-task scheduler"), 104: ("sleep", "sleep 9"),
          105: ("bun", "bun /tmp/try/service/main.ts")}

    def setUp(self):
        p = mock.patch.object(g, "ps", lambda pid: self.PS.get(pid, (None, None)), create=True)
        p.start()
        self.addCleanup(p.stop)
        # a home of its own: the run's shared HOME must not get a stand-in `hc` on its PATH (a later test would run it)
        h = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, h, True)
        home = mock.patch.dict(os.environ, {"HOME": h})
        home.start()
        self.addCleanup(home.stop)
        self.bin, self.share = os.path.join(h, ".local", "bin"), os.path.join(h, ".local", "share", "shepherdr")
        os.makedirs(self.bin, exist_ok=True)
        for part in ("service", "web"):
            os.makedirs(os.path.join(self.share, part), exist_ok=True)
        open(os.path.join(self.bin, "hc"), "a").close()

    def kinds(self, kind, lines, env=None, caller=Position.STAFF):
        for line in lines:
            with self.subTest(line):
                self.assertEqual(verdict(line, env, caller).kind, kind, line)

    def test_a_kill_by_number(self):
        self.kinds(g.REFUSE, ("kill 101", "kill -9 102", "kill -TERM 103", "env kill 101", "kill -s KILL 101"))
        self.kinds(g.RUN, ("kill 104", "kill 105", "kill -0 101", "kill -s 0 102", "kill 99999", "kill %1"))
        self.assertIn("would end the live herdr-core (process 101)", verdict("kill 101").words)

    def test_a_copy_over_the_live_commands_or_install(self):
        b, s = self.bin, self.share
        self.kinds(g.REFUSE, (f"cp /tmp/hc {b}/hc", f"cp hc {b}/", f"install -m755 /tmp/hc {b}", f"mv {b}/hc /tmp/hc",
                              f"ln -sf /tmp/hc {b}/hc", f"cp a.ts {s}/service/main.ts", f"cp -t {s}/service main.ts",
                              f"cp --target-directory={s}/service main.ts", f"install -d {s}/web/x"))
        self.kinds(g.RUN, ("cp a /tmp/b", f"cp {b}/hc /tmp/hc-copy", f"cp x {b}/mytool", f"cp a.ts {s}/notes.md",
                           "cp -r /tmp/a /tmp/b"))

    def test_the_assistants_yes_word_is_held_for_both(self):
        env = dict(ASSISTANT, SHEPHERDR_GUARD_ASKED="1")
        for line in ("kill 101", f"cp /tmp/hc {self.bin}/hc"):
            with self.subTest(line):
                v = verdict(line, env, Position.ASSISTANT)
                self.assertEqual((v.kind, v.need and v.need["command"]), (g.HOLD, line))

    def test_the_stand_in_asks_on_them(self):
        sh = g.risky_sh()
        for word in ("kill)", "cp|mv|install|ln)"):
            self.assertIn(word, sh)


class Destination(unittest.TestCase):
    """11b: the prompt check reads the terminal the send really goes to. shepherdr-task sets its own HC_SESSION at
    import (base.py), so `_guard` judges with the caller's, and a terminal is read only on the session its hc reaches."""

    def test_the_callers_session_is_judged(self):
        seen = []
        look = lambda t, s: seen.append((t, s)) or (None, None)  # noqa: E731
        for given, want in (("default", "default"), (None, "default"), ("shepherdr", "shepherdr")):
            seen.clear()
            with self.subTest(given), mock.patch.object(base, "CALLER_SESSION", given), \
                    mock.patch.dict(os.environ, {"HC_SESSION": "shepherdr", "SHEPHERDR_GUARD_SESSION": "shepherdr"}):
                self.assertEqual(g.cmd_guard(["hc", "send", "t5", "hi"], look=look, storage=need_rows.NeedsFile(tempfile.mkdtemp())), 0)
                self.assertEqual(seen, [("t5", want)])   # the destination alone, on the send's own session

    def test_another_sessions_terminal_is_never_read_as_ours(self):
        with mock.patch.object(base, "hc_json", side_effect=AssertionError("read")):
            self.assertEqual(g.live_look("t5", "default"), (None, None))
            self.assertEqual(g.live_look("t5", "shepherdr-insiders"), (None, None))


if __name__ == "__main__":
    unittest.main()


class MayInstall(unittest.TestCase):
    """11f: the space's switch "Assistant may install and restart Shepherdr" (agents.may_install, off by default). On,
    that space's Assistant runs the install, the undo (the same install from the previous tag) and Stable's own service
    stop and restart, each recorded; a task's agent is still refused; herdr-core and Insiders stay the developer's."""

    OWN = ("shepherdr update", "shepherdr install", "SHEPHERDR_GUARD_ASKED=1 shepherdr update",
           "systemctl --user restart shepherdr.service", "systemctl --user stop shepherdr", "systemctl restart shepherdr",
           "systemctl --user try-restart shepherdr.service", "launchctl kickstart -k gui/501/dev.shepherdr.service",
           "cd ~/install && git checkout ours-3.2.31-3 && shepherdr update",   # the undo: the previous tag, installed
           "shepherdr update && systemctl --user restart shepherdr.service", "sh -c 'shepherdr update'")
    NEVER = ("hc server restart", "hc server stop", "hc update", "systemctl --user restart herdr-core.service",
             "systemctl --user restart shepherdr-insiders.service", "systemctl --user stop hc-serve-shepherdr",
             "systemctl --user restart shepherdr.service herdr-core.service", "systemctl --user disable shepherdr.service",
             "systemctl --user mask shepherdr.service", "shepherdr uninstall", "shepherdr migrate", "shepherdr web serve",
             "shepherdr secrets set X", "pkill -f shepherdr", "killall herdr-core",
             "launchctl kickstart gui/501/dev.shepherdr-insiders.service", "launchctl bootout gui/501/herdr-core",
             "shepherdr install --source /tmp/a-worktree", "shepherdr update --source /tmp/a-worktree",
             "shepherdr update && hc server restart")

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)

    def v(self, line, env=ASSISTANT, caller=Position.ASSISTANT, may=True):
        return g.guard(line, caller, env=dict(env, HOME=self.home), may_install=may)

    def test_on_the_spaces_assistant_runs_its_own_install_and_restart(self):
        for line in self.OWN:
            with self.subTest(line):
                v = self.v(line)
                self.assertEqual(v.kind, g.RUN, v.words)
                self.assertEqual(v.need["source"], "switch")
                self.assertEqual(v.need["command"], line)
                self.assertIn("Assistant may install and restart Shepherdr", v.words)
        self.assertEqual(self.v("shepherdr update && systemctl --user restart shepherdr.service").need["ran"],
                         ["install", "service"])

    def test_on_herdr_core_insiders_and_the_rest_stay_as_today(self):
        for line in self.NEVER:
            with self.subTest(line):
                self.assertEqual(self.v(line).kind, g.REFUSE, line)
                self.assertEqual(self.v(line, dict(ASSISTANT, SHEPHERDR_GUARD_ASKED="1")).kind, g.HOLD, line)

    def test_on_an_install_from_the_recorded_source_only(self):
        src = os.path.join(self.home, "install-folder")
        os.makedirs(src)
        share = os.path.join(self.home, ".local", "share", "shepherdr")
        os.makedirs(share)
        with open(os.path.join(share, "installed.json"), "w") as f:
            json.dump({"source": src}, f)
        self.assertEqual(self.v(f"shepherdr install --source {src}").kind, g.RUN)
        self.assertEqual(self.v(f"shepherdr install --source={src}/").kind, g.RUN)
        self.assertEqual(self.v("shepherdr install --source /tmp/a-worktree").kind, g.REFUSE)

    def test_a_tasks_agent_is_still_refused(self):
        for line in [x for x in self.OWN if "ASKED" not in x]:
            with self.subTest(line):
                self.assertEqual(self.v(line, TASK, Position.STAFF).kind, g.REFUSE)
                # an Assistant's caller with a task's mark is a task's terminal all the same
                self.assertEqual(self.v(line, dict(ASSISTANT, SHEPHERDR_GUARD_SESSION="shepherdr")).kind, g.REFUSE)

    def test_off_all_as_today(self):
        for line in [x for x in self.OWN if "ASKED" not in x]:
            with self.subTest(line):
                self.assertEqual(self.v(line, may=False).kind, g.REFUSE)
                self.assertEqual(self.v(line, dict(ASSISTANT, SHEPHERDR_GUARD_ASKED="1"), may=False).kind, g.HOLD)
        self.assertIs(self.v("systemctl --user status shepherdr.service", may=False), g.OK)


class MayInstallRecord(unittest.TestCase):
    """11f through `shepherdr-task _guard` (cmd_guard): the switch read for the caller's own space, each run it lets
    through recorded (exit 78, the stand-in runs it), everything else as today."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.storage = need_rows.NeedsFile(self.tmp)
        self.let = os.path.join(self.tmp, "guard-let.json")

    def run_guard(self, words, who="assistant:sp1", on=("sp1",), env=ASSISTANT, caller=Position.ASSISTANT, **kw):
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            code = g.cmd_guard(words, env=dict(env, HOME=os.environ["HOME"]), look=None, storage=self.storage,
                               caller=caller, who=who, folder="/x/install", switch=lambda s: s in on,
                               let_file=self.let, **kw)
        return code, err.getvalue()

    def test_a_run_on_the_switch_is_recorded(self):
        code, err = self.run_guard(["systemctl", "--user", "restart", "shepherdr.service"])
        self.assertEqual(code, g.LET)
        self.assertIn("is on", err)
        code, _ = self.run_guard(["shepherdr", "update"])
        self.assertEqual(code, g.LET)
        runs = g.let_runs(self.let)
        self.assertEqual([(r["command"], r["space"], r["ran"], r["folder"]) for r in runs],
                         [("systemctl --user restart shepherdr.service", "sp1", ["service"], "/x/install"),
                          ("shepherdr update", "sp1", ["install"], "/x/install")])
        self.assertTrue(all(isinstance(r["at"], int) for r in runs))
        self.assertEqual(need_rows.open_needs(self.storage), [])

    def test_it_keeps_the_last_ones(self):
        for _ in range(g.LET_KEPT + 3):
            self.run_guard(["shepherdr", "update"])
        self.assertEqual(len(g.let_runs(self.let)), g.LET_KEPT)

    def test_another_spaces_switch_a_task_and_herdr_core_are_as_today(self):
        for words, kw in ((["shepherdr", "update"], {"who": "assistant:sp2"}),
                          (["shepherdr", "update"], {"who": "worker:x#1", "env": TASK, "caller": Position.STAFF}),
                          (["hc", "server", "restart"], {}),
                          (["systemctl", "--user", "restart", "shepherdr-insiders.service"], {})):
            with self.subTest(words, **{k: str(v) for k, v in kw.items()}):
                self.assertEqual(self.run_guard(words, **kw)[0], 77)
        self.assertEqual(g.let_runs(self.let), [])

    def test_switch_only_never_refuses(self):
        """The stand-in's call with guard-intent off: 78 when the switch lets it through, else 0 (the sh rules decide)."""
        self.assertEqual(self.run_guard(["--switch-only", "shepherdr", "update"])[0], g.LET)
        self.assertEqual(self.run_guard(["--switch-only", "shepherdr", "update"], on=())[0], 0)
        self.assertEqual(self.run_guard(["--switch-only", "shepherdr", "uninstall"])[0], 0)
        self.assertEqual(self.run_guard(["--switch-only", "shepherdr", "update"], who="worker:x#1", env=TASK,
                                        caller=Position.STAFF)[0], 0)
        self.assertEqual(len(g.let_runs(self.let)), 1)
        self.assertEqual(need_rows.open_needs(self.storage), [])

    def test_the_switch_is_the_spaces_own_and_off_by_default(self):
        from shepherdr_task import settings as S
        path = os.path.join(self.tmp, "settings.json")
        with open(path, "w") as f:
            json.dump({"version": 1, "spaces": {"sp1": {"agents": {"may_install": True}}, "sp3": {"agents": {"may_install": False}}}}, f)
        with mock.patch.object(S, "SETTINGS", path):
            self.assertEqual([g.may_install_on(s) for s in ("sp1", "sp2", "sp3")], [True, False, False])
        with mock.patch.object(S, "SETTINGS", os.path.join(self.tmp, "none.json")):
            self.assertFalse(g.may_install_on("sp1"))
