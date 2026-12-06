"""A space's chat is woken only by news it must act on (dmalis/shepherdr#1143): the rest rides along with its next
real wake, news.py's one list. Through the news pass and the chat's prompt hook; hc is never run."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import task_kit  # noqa: E402
import test_task_needs  # noqa: E402

sys.path.insert(0, task_kit.BIN)

from shepherdr_task import assistant_settings, launch, news, reactions, urgent  # noqa: E402

Store = test_task_needs.Store

ATTENTION = ({"status": "needs", "needs": "attention", "why": "Checks failing"}, "waiting", None)
REPLY = ({"status": "needs", "needs": "reply", "why": "Which branch?"}, "waiting", None)
STOPPED = ({"status": "needs", "needs": "stopped", "why": "Agent stopped"}, "failed", None)
PROMPT = ({"status": "needs", "needs": "asks", "why": "Asks to use a tool"}, "needs-you", None)
WORKING = ({"status": "working", "needs": None, "why": None}, None, None)
QUIET = ({"status": "working", "needs": None, "why": None}, None, ("quiet:1", "went quiet: nothing for 25 min"))
READY = ({"status": "ready", "needs": None, "why": None}, "ready", None)
DONE = ({"status": "done", "needs": None, "why": None}, "done", None)


class Chat(unittest.TestCase):
    """Two tasks of one space, its chat in terminal asst-1 (a Claude Code one), both read once already."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store([{"id": i, "title": title, "state": "running", "space": "sp1"}
                            for i, title in ((4, "Fix login"), (5, "Dark theme"))])
        self.store.loc["folder"] = self.tmp
        self.states = {4: WORKING, 5: WORKING}
        self.terminals = {}
        self.chat = self.open_chat("asst-1")
        self.sent, self.busy, self.labelled = [], False, []
        for mod, name, value in (
                (news, "NEWS", os.path.join(self.tmp, "news.json")), (news, "HELD", os.path.join(self.tmp, "held.json")),
                (news, "RIDING", os.path.join(self.tmp, "riding.json")), (news, "NEWS_SETTLE_MS", -1),
                (news, "store_files", lambda folder=None: ["/f.json"]),
                (news, "read_list", lambda p: {"folder": self.tmp, "tasks": self.store.data["tasks"]}),
                (news, "locate", lambda f: self.store.loc), (news, "Store", lambda loc, write=True: self.store),
                (news, "coordinator_in", lambda space: self.chat), (news, "live_agents", lambda *a: []),
                (news, "task_agents", lambda *a: ([], [])),
                (news, "news_state", lambda s, t, live, helpers=(): (dict(self.states[t["id"]][0]), *self.states[t["id"]][1:])),
                (news, "hc_json", lambda *a: self.terminals.get(a[-1], {}) if a[0] == "get" else {}),
                (news, "news_send", self.send), (news, "run", self.run_hc), (urgent, "run", self.run_hc),
                (assistant_settings, "settings_pass", lambda *a: None), (reactions, "reactions_pass", lambda *a: None)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.run_pass()   # the first look: old news isn't news

    def open_chat(self, address, app="claude"):
        self.terminals[address] = {"address": address, "state": "live", "turn": 3, "status": {"state": "idle", "app": app},
                                   "labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1",
                                              "shepherdr.agent": app}}
        return address

    def send(self, to, text, **k):
        if self.busy:
            return False
        if k.get("claim") and not k["claim"]():   # news_send's own: asked right before the paste
            return False
        self.sent.append((to, text))
        return True

    def run_hc(self, args, **_):
        if args[:2] == ["hc", "label"]:
            name, value = args[3].split("=", 1)
            self.terminals[args[2]]["labels"][name] = value
        return mock.Mock(returncode=0, stdout="", stderr="")

    def run_pass(self):
        report = {}
        news.news_pass(report)
        return report

    def now_is(self, task, state, **fields):
        """The task changed: the pass reads it."""
        self.states[task] = state
        t = next(t for t in self.store.data["tasks"] if t["id"] == task)
        t.update(fields)
        t["state"] = {"ready": "ready", "done": "done"}.get(state[0]["status"], "running")
        return self.run_pass()

    def has_hook(self, address="asst-1"):
        """Its prompt hook ran, as on its first message."""
        return news.prompt_news(address, "Start")

    @staticmethod
    def events(text):
        """(task title, event) of each news line, in order."""
        import re
        return [(next(t for t in ("Fix login", "Dark theme") if t in line), re.search(r'event="([a-z-]+)"', line).group(1))
                for line in text.split("\n") if line.startswith("<shepherdr-news")]

    def sends(self):
        return [self.events(text) for _, text in self.sent]


class WhatWakes(Chat):
    """The one list: what is typed into the chat at once, and what waits."""

    def told_at_once(self, state, urgent=False, **fields):
        self.has_hook()
        if urgent:
            fields["urgent"] = 1   # the developer's mark: when it was set
        self.now_is(4, state, **fields)
        return [event for lines in self.sends() for _, event in lines]

    def test_what_the_chat_must_act_on_wakes_it(self):
        for name, state, fields, event in (
                ("a prompt that is the person's", PROMPT, {}, "needs-you"),
                ("a stop", STOPPED, {}, "failed"),
                ("a reply it owes, a landing decision too", REPLY, {}, "waiting"),
                ("a quiet task", QUIET, {}, "stalled"),
                ("a ready task", READY, {}, "ready"),
                ("done with something unproven", DONE, {"merged": True, "unproven": ["phone layout"]}, "done"),
                ("done by its Merge setting, with what it found", DONE, {"closed_alone": True, "summary": "Two stale locks"}, "done")):
            with self.subTest(name):
                self.setUp()
                self.assertEqual(self.told_at_once(state, **fields), [event])

    def test_what_it_need_not_act_on_waits(self):
        for name, state, fields in (
                ("a wait Shepherdr handles", ATTENTION, {"attention": "Checks failing"}),
                ("done and merged", DONE, {"merged": True}),
                ("done by its Merge setting, nothing found", DONE, {"closed_alone": True})):
            with self.subTest(name):
                self.setUp()
                self.assertEqual(self.told_at_once(state, **fields), [])

    def test_working_again_waits(self):
        self.has_hook()
        self.now_is(4, REPLY)
        self.sent.clear()
        self.now_is(4, WORKING)
        self.assertEqual(self.sends(), [])

    def test_an_urgent_tasks_lines_all_wake(self):
        self.assertEqual(self.told_at_once(ATTENTION, urgent=True, attention="Checks failing"), ["waiting"])


class RidesAlong(Chat):
    def test_it_goes_with_the_next_real_wake_older_first_and_once(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.assertEqual(self.sends(), [])
        self.now_is(5, STOPPED)
        self.assertEqual(self.sends(), [[("Fix login", "done"), ("Dark theme", "failed")]])
        self.run_pass()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.has_hook(), "")

    def test_the_prompt_hook_hands_it_over_with_any_other_turn_once_and_in_order(self):
        self.has_hook()
        self.now_is(5, DONE, merged=True)
        self.now_is(4, DONE, merged=True)
        got = news.prompt_news("asst-1", "How is it going?")
        self.assertEqual(self.events(got), [("Dark theme", "done"), ("Fix login", "done")])
        self.assertEqual(news.prompt_news("asst-1", "And now?"), "")

    def test_only_its_own_spaces_chat_gets_it(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.terminals["w1"] = {"address": "w1", "state": "live", "labels": {"shepherdr.task": "x#9"}}
        self.assertEqual(news.prompt_news("w1", "Go on"), "")
        self.assertEqual(self.events(news.prompt_news("asst-1", "Go on")), [("Fix login", "done")])

    def test_a_command_of_the_clis_own_takes_nothing(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.assertEqual(news.prompt_news("asst-1", "/model"), "")
        self.assertEqual(self.events(news.prompt_news("asst-1", "Go on")), [("Fix login", "done")])

    def test_a_newer_word_on_the_same_task_replaces_the_held_one(self):
        self.has_hook()
        self.now_is(4, ATTENTION, attention="Checks failing")
        self.now_is(4, WORKING)
        self.assertEqual(self.events(news.prompt_news("asst-1", "Go on")), [("Fix login", "working-again")])

    def test_it_is_never_dropped_for_its_age_or_its_task_going(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.store.data["tasks"] = [t for t in self.store.data["tasks"] if t["id"] != 4]
        with mock.patch.object(news, "now", lambda: 4_000_000_000_000):
            self.run_pass()
        self.assertEqual(self.events(news.prompt_news("asst-1", "Go on")), [("Fix login", "done")])

    def test_a_chat_that_cant_take_it_now_keeps_it(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.busy = True
        self.now_is(5, STOPPED)
        self.assertEqual(self.sent, [])
        self.busy = False
        self.run_pass()
        self.assertEqual(self.sends(), [[("Fix login", "done"), ("Dark theme", "failed")]])

    def test_the_hook_takes_nothing_while_the_pass_is_typing_it(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        seen = []

        def send(to, text, **k):
            seen.append(news.prompt_news("asst-1", text))   # the typed batch's own prompt hook
            self.sent.append((to, text))
            return True
        with mock.patch.object(news, "news_send", send):
            self.now_is(5, STOPPED)
        self.assertEqual(seen, [""])
        self.assertEqual(self.sends(), [[("Fix login", "done"), ("Dark theme", "failed")]])

    def test_what_is_over_the_hooks_room_stays_for_the_next_prompt(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.now_is(5, DONE, merged=True)
        with mock.patch.object(news, "PROMPT_ROOM", 150):
            self.assertEqual(self.events(news.prompt_news("asst-1", "one")), [("Fix login", "done")])
            self.assertEqual(self.events(news.prompt_news("asst-1", "two")), [("Dark theme", "done")])

    def test_a_setting_notice_goes_with_the_next_wake_and_is_noted_told_then(self):
        self.has_hook()
        labels = self.terminals["asst-1"]["labels"]
        labels["shepherdr.settings"] = "review:before"
        line = '<shepherdr-setting name="review" value="on" scope="everywhere">Review is now on.</shepherdr-setting>'
        news.ride_setting("asst-1", "sp1", line, was="review:before", labels={"shepherdr.settings": "review:after"})
        self.run_pass()
        self.assertEqual((self.sent, labels["shepherdr.settings"]), ([], "review:before"))
        self.now_is(5, STOPPED)
        self.assertEqual(self.sent[0][1].split("\n")[0], line)
        self.assertEqual(labels["shepherdr.settings"], "review:after")
        self.assertEqual(news.prompt_news("asst-1", "Hi"), "")

    def test_a_recorded_line_the_hook_cant_claim_whole_stays_owed(self):
        from shepherdr_task import fan_send
        self.has_hook()
        self.terminals["asst-1"]["labels"]["shepherdr.settings"] = "review:before"
        news.ride_setting("asst-1", "sp1", "<shepherdr-setting name=\"all\">Both changed.</shepherdr-setting>",
                          was="review:before", labels={}, recorded=[("m1", "a"), ("m2", "a")])
        undone = []

        def trying(mid, *a, **k):
            if mid == "m2":
                raise OSError("the store refused")
        with mock.patch.object(fan_send, "trying", trying), mock.patch.object(fan_send, "typed", lambda *a, **k: None), \
                mock.patch.object(fan_send, "untried", lambda mid, *a, **k: undone.append(mid)):
            self.assertEqual(news.prompt_news("asst-1", "Hi"), "")
        self.assertEqual(undone, ["m1"], "the one claimed goes back to owed: never left as maybe sent")
        with mock.patch.object(fan_send, "trying", lambda *a, **k: None), mock.patch.object(fan_send, "typed", lambda *a, **k: None):
            self.assertIn("Both changed.", news.prompt_news("asst-1", "Hi"))

    def test_a_line_read_beside_one_that_wakes_is_the_next_turns_too_when_the_chat_cant_be_typed_to(self):
        self.has_hook()
        self.busy = True   # the person is writing to it
        self.states[5] = STOPPED
        self.now_is(4, DONE, merged=True)   # one pass reads both: a stop and a quiet done
        self.assertEqual(self.sent, [])
        self.assertEqual(self.events(news.prompt_news("asst-1", "Go on")), [("Fix login", "done")])
        self.busy = False
        self.run_pass()
        self.assertEqual(self.sends(), [[("Dark theme", "failed")]], "the stop wakes it; the done isn't said twice")

    def test_a_hook_that_fails_before_its_answer_is_out_loses_nothing(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)

        def broken(text):
            raise BrokenPipeError("claude went")
        with self.assertRaises(BrokenPipeError):
            news.prompt_news("asst-1", "Go on", broken)
        self.assertEqual(self.events(news.prompt_news("asst-1", "Go on again")), [("Fix login", "done")])

    def test_a_failure_after_its_answer_went_out_says_nothing_twice(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        said = []
        with mock.patch.object(news, "_noted", side_effect=OSError("hc is gone")):
            got = news.prompt_news("asst-1", "Go on", said.append)
        self.assertEqual((self.events(got), said), ([("Fix login", "done")], [got]))
        self.assertEqual(news.prompt_news("asst-1", "Again"), "")

    def test_a_setting_notice_that_cant_be_claimed_never_stops_a_failure_waking_the_chat(self):
        from shepherdr_task import fan_send
        self.has_hook()
        self.terminals["asst-1"]["labels"]["shepherdr.settings"] = "review:before"
        line = '<shepherdr-setting name="review" value="on" scope="everywhere">Review is now on.</shepherdr-setting>'
        news.ride_setting("asst-1", "sp1", line, was="review:before", labels={}, recorded=[("m1", "a")])

        def trying(*a, **k):
            raise OSError("the store refused")
        with mock.patch.object(fan_send, "trying", trying), mock.patch.object(fan_send, "typed", lambda *a, **k: None), \
                mock.patch.object(fan_send, "untried", lambda *a, **k: None):
            self.now_is(5, STOPPED)
        self.assertEqual(self.sends(), [[("Dark theme", "failed")]])
        self.assertNotIn("Review is now on.", self.sent[0][1])
        with mock.patch.object(fan_send, "trying", lambda *a, **k: None), mock.patch.object(fan_send, "typed", lambda *a, **k: None):
            self.assertIn("Review is now on.", news.prompt_news("asst-1", "Hi"))

    def test_a_chat_without_the_hook_is_woken_as_before(self):
        self.now_is(4, DONE, merged=True)
        self.assertEqual(self.sends(), [[("Fix login", "done")]])

    def test_a_codex_chat_is_woken_as_before(self):
        self.has_hook()
        self.open_chat("asst-1", app="codex")
        self.now_is(4, DONE, merged=True)
        self.assertEqual(self.sends(), [[("Fix login", "done")]])

    def test_a_chat_on_another_machine_is_woken_as_before(self):
        self.chat = self.open_chat("vm2/asst-9")
        self.has_hook("vm2/asst-9")
        self.now_is(4, DONE, merged=True)
        self.assertEqual(self.sends(), [[("Fix login", "done")]])

    def test_a_chat_that_ended_hands_it_to_the_next_one(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.chat = None
        self.run_pass()
        self.chat = self.open_chat("asst-2")
        # its first message (the handoff) runs its prompt hook
        self.assertEqual(self.events(news.prompt_news("asst-2", "Carry on")), [("Fix login", "done")])
        self.run_pass()
        self.assertEqual(self.sent, [])

    def test_a_next_chat_without_the_hook_is_sent_it(self):
        self.has_hook()
        self.now_is(4, DONE, merged=True)
        self.chat = self.open_chat("asst-2", app="codex")
        self.run_pass()
        self.assertEqual(self.sent[-1][0], "asst-2")
        self.assertEqual(self.sends(), [[("Fix login", "done")]])
        self.run_pass()
        self.assertEqual(len(self.sent), 1)


class Hook(Chat):
    """`shepherdr-task _held-news`, the chat's UserPromptSubmit hook: Claude Code's JSON in, its JSON out."""

    def run_hook(self, stdin, terminal="asst-1"):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": terminal}), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)), mock.patch.object(sys, "stdout", out):
            news.cmd_held_news(None)
        return out.getvalue()

    def test_its_answer_is_the_prompts_extra_context(self):
        self.assertEqual(self.run_hook('{"hook_event_name": "UserPromptSubmit", "prompt": "Start"}'), "")
        self.now_is(4, DONE, merged=True)
        got = json.loads(self.run_hook('{"hook_event_name": "UserPromptSubmit", "prompt": "Hi"}'))["hookSpecificOutput"]
        self.assertEqual(got["hookEventName"], "UserPromptSubmit")
        self.assertIn('"Fix login" is done: merged', got["additionalContext"].replace("&quot;", '"'))

    def test_it_never_fails_a_prompt(self):
        with mock.patch.object(news, "prompt_news", side_effect=OSError("no store")):
            self.assertEqual(self.run_hook('{"prompt": "Hi"}'), "")
        self.assertEqual(self.run_hook("not json"), "")

    def test_every_claude_chat_starts_with_it_once_and_no_worker_does(self):
        def hooks(argv):
            return json.loads(argv[argv.index("--settings") + 1])["hooks"].get("UserPromptSubmit", [])
        started = launch.assistant_ask_wait(["claude"])
        [entry] = hooks(launch.assistant_ask_wait(started))
        self.assertRegex(entry["hooks"][0]["command"], r"shepherdr-task'? _held-news 2>/dev/null \|\| true$")
        self.assertEqual(hooks(launch.with_ask_wait(["claude"], assistant=False)), [])
        self.assertEqual(launch.assistant_ask_wait(["codex"]), ["codex"])

    def test_the_persons_own_prompt_hooks_stay(self):
        theirs = {"hooks": [{"type": "command", "command": "their-hook"}]}
        argv = ["claude", "--settings", json.dumps({"hooks": {"UserPromptSubmit": [theirs]}})]
        got = json.loads(launch.assistant_ask_wait(argv)[2])["hooks"]["UserPromptSubmit"]
        self.assertEqual((got[0], len(got)), (theirs, 2))


class SettingNotices(unittest.TestCase):
    """A setting notice rides along too: the label says it was told only once it was."""
    A = test_task_needs.AssistantSettings
    setUp_settings, write, assistant = A.setUp, A.write, A.assistant

    def setUp(self):
        self.setUp_settings()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for name, value in (("RIDING", os.path.join(tmp, "riding.json")), ("NEWS", os.path.join(tmp, "news.json")),
                            ("coordinator_in", lambda space: "t5"), ("hc_json", self.aset.hc_json), ("run", self.aset.run)):
            p = mock.patch.object(news, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.write({"everywhere": {"tasks": {"review_rounds": 2}}})
        self.assistant()
        self.aset.session_note("t5")
        news.prompt_news("t5", "Start")

    def change(self, rounds):
        self.write({"everywhere": {"tasks": {"review_rounds": rounds}}})
        self.aset.settings_pass({}, {})

    def label(self):
        return self.terminals["t5"]["labels"]["shepherdr.settings"]

    def test_it_wakes_nobody_and_goes_with_the_next_prompt_once(self):
        before = self.label()
        self.change(3)
        self.assertEqual((self.sent, self.label()), ([], before))
        got = news.prompt_news("t5", "Hi")
        self.assertEqual(got.count('<shepherdr-setting name="review"'), 1)
        self.assertNotEqual(self.label(), before)
        self.assertEqual(news.prompt_news("t5", "Hi again"), "")
        self.aset.settings_pass({}, {})
        self.assertEqual((self.sent, news.prompt_news("t5", "Still?")), ([], ""))

    def test_only_the_latest_value_is_told(self):
        self.change(3)
        self.change(4)
        got = news.prompt_news("t5", "Hi")
        self.assertEqual(got.count('<shepherdr-setting name="review"'), 1)
        self.assertIn('value="on" scope="everywhere"', got)
        self.assertIn("4", got)

    def test_one_set_back_says_nothing(self):
        self.change(3)
        self.change(2)
        self.assertEqual(news.prompt_news("t5", "Hi"), "")

    def test_one_the_chat_was_told_otherwise_since_is_not_said_again(self):
        self.change(3)
        self.aset.session_note("t5")   # a new session (/clear): told all its settings
        self.assertEqual(news.prompt_news("t5", "Hi"), "")


if __name__ == "__main__":
    unittest.main()
