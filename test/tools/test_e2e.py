"""The e2e run's pure parts (test/e2e, dmalis/shepherdr#730): the judges, setup picking, trust-prompt reading, question
fingerprints, waits on the person and the hand-in's unproven lines. The run itself needs a throwaway service, real
agents and the private scratch repo, so it runs by hand (test/e2e/README.md), never in the check."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)

import json  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from unittest import mock  # noqa: E402
import unittest  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "test", "e2e"))
import observe  # noqa: E402
import report  # noqa: E402
import run  # noqa: E402
import setups  # noqa: E402


def seen(name, **kw):
    o = observe.Observed(setups.BY_NAME[name])
    for k, v in kw.items():
        setattr(o, k, v)
    return o


GH = {"state": "MERGED", "head_matches": True, "checks": "success"}   # GitHub's record of a clean landing
CARD = {"from": 40, "on": "person", "why": "Ready · waits for your Accept", "kind": "card"}
GUESS = {"from": 40, "on": "person", "why": "Ready, not merging on its own (Ready)", "kind": "inferred"}


class Judges(unittest.TestCase):
    def test_hands_off_lands_with_no_person_action(self):
        self.assertTrue(setups.judge_hands_off(seen("hands-off", task="E-1", merged_at=60, landed_pr=GH))[0])
        ok, why = setups.judge_hands_off(seen("hands-off", task="E-1", merged_at=60, landed_pr=GH,
                                              person_actions=[{"what": "Accept"}]))
        self.assertFalse(ok)
        self.assertIn("Accept", why)
        self.assertFalse(setups.judge_hands_off(seen("hands-off", task="E-1"))[0])

    def test_a_run_stopped_on_a_prompt_is_never_a_pass(self):
        stop = {"where": "t4 (reviewer) shows Claude Code's folder-trust prompt in /clone", "cards": []}
        for name in setups.BY_NAME:
            o = seen(name, task="E-1", merged_at=60, landed_pr=GH, stopped_on_prompt=stop, unproven=["x"])
            ok, why = setups.BY_NAME[name]["judge"](o)
            self.assertFalse(ok, name)
            self.assertTrue(why.startswith("stopped on a prompt"), name)

    def test_an_old_run_that_answered_a_prompt_never_judges_green(self):
        by_hand = [{"at": 5, "what": "answered Claude Code's folder-trust prompt in t2 (worker)"}]
        o = seen("mvp", task="E-1", merged_at=60, landed_pr=GH, unproven=["x"], by_hand=by_hand)
        ok, why = setups.BY_NAME["mvp"]["judge"](o)
        self.assertFalse(ok)
        self.assertIn("no answer to a prompt counts", why)

    def test_a_refused_answer_is_no_person_action(self):
        acts = [{"at": 9, "what": "answered \"Merge?\" with \"Yes\" (refused)", "ok": False}]
        self.assertTrue(setups.judge_hands_off(seen("hands-off", task="E-1", merged_at=60, landed_pr=GH,
                                                    person_actions=acts))[0])

    def test_landed_needs_githubs_own_record(self):
        for pr, word in ((None, "none read"), ({**GH, "state": "OPEN"}, "OPEN"),
                         ({**GH, "head_matches": False}, "another head"), ({**GH, "checks": "failure"}, "failed checks")):
            ok, why = setups.judge_hands_off(seen("hands-off", task="E-1", merged_at=60, landed_pr=pr))
            self.assertFalse(ok, word)
            self.assertIn(word, why)

    def test_careful_reaches_the_developers_accept_neither_a_pass_nor_a_failure(self):
        good = dict(task="E-1", reviewed=True, waited_for_person=True, waits=[CARD], reached_accept={"at": 50, "why": "x"})
        ok, why = setups.judge_careful(seen("careful", **good))
        self.assertIsNone(ok)
        self.assertEqual(setups.verdict_word((ok, why)), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertIs(setups.judge_careful(seen("careful", **{**good, "reviewed": False}))[0], False)
        # the run's own 90-second guess is no card saying so
        ok, why = setups.judge_careful(seen("careful", **{**good, "waits": [GUESS]}))
        self.assertFalse(ok)
        self.assertIn("guessed", why)
        # it merged with nothing accepting it, or showed the wait but not at its Ready card
        self.assertIn("nothing accepted it", setups.judge_careful(seen("careful", **good, merged_at=50))[1])
        self.assertIs(setups.judge_careful(seen("careful", **{**good, "reached_accept": None}))[0], False)

    def test_a_run_that_accepted_for_the_developer_never_judges_green_again(self):
        old = dict(task="E-1", reviewed=True, waits=[CARD], merged_at=90, landed_pr=GH,
                   person_actions=[{"at": 60, "what": "Accept"}])
        for name in ("careful", "ask-first", "hands-off"):
            ok, why = setups.BY_NAME[name]["judge"](seen(name, **old))
            self.assertIs(ok, False, name)
            self.assertIn("only the developer's own Accept", why, name)

    def test_the_verdict_words(self):
        for result, word in (((True, "x"), "PASS"), ((False, "x"), "FAIL"), ((None, "not run: x"), "not run"),
                             ((False, "stopped on a prompt, which"), "STOPPED ON A PROMPT"),
                             ((False, "a prompt check was unresolved, so"), "PROMPT CHECK UNRESOLVED"),
                             ((None, "reached the developer's Accept: x"), "REACHED THE DEVELOPER'S ACCEPT")):
            self.assertEqual(setups.verdict_word(result), word)

    def test_an_older_report_reads_its_wait_kind_from_the_words(self):
        self.assertEqual(setups.wait_kind({"why": "Ready, not merging on its own (Ready)"}), "inferred")
        self.assertEqual(setups.wait_kind({"why": "t4 blocked on its screen: ☐ x"}), "screen")
        self.assertEqual(setups.wait_kind({"why": "Ask me first: division"}), "card")

    def test_mvp_starts_at_once_lands_and_names_the_unproven(self):
        good = dict(task="E-1", merged_at=60, landed_pr=GH, unproven=["Not reviewed"])
        self.assertTrue(setups.judge_mvp(seen("mvp", **good))[0])
        self.assertFalse(setups.judge_mvp(seen("mvp", **good, reviewed=True))[0])
        self.assertFalse(setups.judge_mvp(seen("mvp", **{**good, "unproven": []}))[0])
        asked = [{"text": "Which file?", "before_task": True}]
        self.assertIn("asked before", setups.judge_mvp(seen("mvp", **good, questions=asked))[1])
        held = seen("mvp", task="E-1", waited_for_person=True, wait_reason="Without review: waits for your Accept")
        self.assertIn("Without review", setups.judge_mvp(held)[1])

    def test_mvp_fails_when_the_person_had_to_nudge_it(self):
        nudge = [{"at": 130, "what": "asked again: \"Is it running? Please start it now.\""}]
        ok, why = setups.judge_mvp(seen("mvp", task="E-1", merged_at=60, landed_pr=GH, unproven=["x"],
                                        person_actions=nudge))
        self.assertFalse(ok)
        self.assertIn("asked again", why)

    def test_ask_first_holds_says_why_and_reaches_the_developers_accept(self):
        hold = {**CARD, "why": "Ask me first: division"}
        ok = seen("ask-first", task="E-1", reviewed=True, waited_for_person=True, wait_reason="Ask me first: division",
                  waits=[hold], reached_accept={"at": 50, "why": "x"})
        self.assertEqual(setups.verdict_word(setups.judge_ask_first(ok)), "REACHED THE DEVELOPER'S ACCEPT")
        unreviewed = seen("ask-first", task="E-1", waited_for_person=True, wait_reason="Ask me first: division", waits=[hold],
                          reached_accept={"at": 50, "why": "x"})
        self.assertIn("no review", setups.judge_ask_first(unreviewed)[1], "its review is on: what it reaches is reviewed")
        vague = seen("ask-first", task="E-1", reviewed=True, waits=[CARD], wait_reason="Waits for your Accept")
        self.assertFalse(setups.judge_ask_first(vague)[0])
        self.assertFalse(setups.judge_ask_first(seen("ask-first", task="E-1", reviewed=True, merged_at=50))[0])
        merged = seen("ask-first", task="E-1", reviewed=True, wait_reason="Ask me first: division", waits=[hold], merged_at=80, landed_pr=GH)
        ok, why = setups.judge_ask_first(merged)
        self.assertFalse(ok)
        self.assertIn("nothing accepted it", why)
        unready = seen("ask-first", task="E-1", reviewed=True, wait_reason="Ask me first: division", waits=[hold])
        self.assertIs(setups.judge_ask_first(unready)[0], False)

    def test_main_breaks_holds_on_a_confirmed_red_main_and_never_merges_on_it(self):
        self.assertIsNone(setups.judge_main_breaks(seen("main-breaks", not_run="slice 3a isn't built"))[0])
        good = dict(task="E-1", held_for_red=True, merged_at=9, landed_pr=GH, red_confirmed="failure")
        self.assertTrue(setups.judge_main_breaks(seen("main-breaks", **good))[0])
        self.assertFalse(setups.judge_main_breaks(seen("main-breaks", **good, merged_on_red=True))[0])
        self.assertIn("never failed", setups.judge_main_breaks(seen("main-breaks", **{**good, "red_confirmed": "success"}))[1])

    def test_red_means_main_or_base_not_any_word_with_red_in_it(self):
        self.assertTrue(observe.RED_BASE.search("Waits: main is red"))
        self.assertTrue(observe.RED_BASE.search("its base is red, so it waits"))
        self.assertFalse(observe.RED_BASE.search("a review is required"))
        self.assertFalse(observe.RED_BASE.search("Ready, reviewed"))


class Setups(unittest.TestCase):
    def test_all_in_order_and_by_name(self):
        self.assertEqual([s["name"] for s in setups.pick(["all"])],
                         ["hands-off", "careful", "mvp", "ask-first", "main-breaks", "questions", "settings-by-talk"])
        self.assertEqual([s["name"] for s in setups.pick(["mvp", "careful"])], ["careful", "mvp"])
        with self.assertRaises(SystemExit):
            setups.pick(["nope"])

    def test_switches_lay_the_setup_over_the_base(self):
        sw = setups.switches(setups.BY_NAME["mvp"])
        self.assertEqual(sw["review_rounds"], 0)
        self.assertEqual(sw["must_fix"], "blocker")
        self.assertEqual(setups.switches(setups.BY_NAME["ask-first"])["ask_first_for"], ["division"])


class FakeHc:
    """A recording hc: the run's only way into an agent's terminal. A prompt-safe run never calls `keys` or `send`."""
    def __init__(self):
        self.calls = []
        self.app = tempfile.mkdtemp()   # the service's folder: no open cards in it

    def hc(self, *args, **kw):
        self.calls.append(args)
        return type("R", (), {"stdout": "{}", "returncode": 0})()


class StoppingOnAPrompt(unittest.TestCase):
    """The runner's own logic (a fake terminal list and screens; the real run needs agents and the private repo)."""
    TRUST = "Do you trust the files?\n❯ 1. Yes, I trust this folder\n  2. No, exit\n"

    def meeting(self, screen, status="blocked", agent="claude-code", needs=None, held_for=0, **term_kw):
        r = run.Run.__new__(run.Run)
        r.svc, r.mine, r.assistant_ids, r.held_since = FakeHc(), ["/clone"], set(), {}
        r.unread, r.terminals_unread, r.listed, r.chat_key, r.space = {}, False, True, None, None
        term = {"address": "t7", "state": "live", "agent": agent, "status": status, "cwd": "/clone", "template": "worker", **term_kw}
        if agent is None:
            del term["agent"]
        r.terminals, r.screen = (lambda: [term]), (lambda address: screen)
        r.snapshot = lambda: {"needs": needs or []}   # what a page gets: the service's Needs you cards
        r.tasks = lambda folder: []
        if held_for:
            r.held_since["t7"] = time.time() - held_for
        return r, observe.Observed(setups.BY_NAME["mvp"])

    def test_a_run_that_meets_claude_trust_stops_and_presses_nothing(self):
        r, o = self.meeting(self.TRUST)
        prompt = r.prompt_now(o)
        self.assertIn("t7 (worker) shows Claude Code's folder-trust prompt in /clone", prompt["where"])
        with mock.patch.object(run, "PROMPT_CARD_S", 0):
            r.stop_on_prompt(o, prompt)
        self.assertEqual(o.stopped_on_prompt["where"], prompt["where"])
        self.assertEqual(r.svc.calls, [], "nothing answered the prompt: no hc keys, no hc send")
        self.assertEqual(setups.BY_NAME["mvp"]["judge"](o)[1][:23], "stopped on a prompt, wh")

    def test_the_card_is_read_after_the_stop_and_a_silent_one_is_a_problem(self):
        trust_card = {"id": "scr-t7-1", "chat": "E-1/worker", "task": "E-1", "place": "sp1",
                      "question": {"title": "Trust this folder?", "press": True,
                                   "trust": {"cli": "Claude Code", "folder": "/clone", "matched": "/clone",
                                             "waits": "Claude Code won't start in /clone until you trust this folder."},
                                   "choices": [{"label": "Yes, I trust this folder"}, {"label": "No, exit"}]}}
        for needs, problems in (([], 1), ([trust_card], 0)):
            r, o = self.meeting(self.TRUST, needs=needs)
            with mock.patch.object(run, "PROMPT_CARD_S", 0.05), mock.patch.object(run, "POLL_S", 0.01):
                r.stop_on_prompt(o, r.prompt_now(o))
            found = [p for p in o.problems if "Needs you" in p["what"] or "didn't name" in p["what"]]
            self.assertEqual(len(found), problems, needs)
            self.assertEqual(r.svc.calls, [])

    def test_a_run_that_meets_codex_trust_stops_the_same_way(self):
        r, o = self.meeting("Trust this folder?\n› 1. Trust and continue\n  2. Back\n", agent="codex")
        self.assertIn("Codex's folder-trust screen", r.prompt_now(o)["where"])

    def test_codex_startup_screens_stop_the_run_whatever_hc_says_the_terminal_is_doing(self):
        for screen, word in (("Hooks need review\n  1. Review hooks\n", "hooks review"),
                             ("  Select Model and Effort\n› 1. gpt-6 (default)\n", "model menu")):
            for status in ("idle", "working", None, {"state": "working"}):
                r, o = self.meeting(screen, status=status, agent="codex")
                self.assertIn(word, r.prompt_now(o)["where"], (word, status))

    def test_an_agent_held_on_a_screen_stops_the_run_after_the_limit_not_before(self):
        menu = ("● I added the task.\n  Teach auto mode about your environment?\n  ❯ Also scan shell history     on\n"
                "    Continue\n  ↑/↓ to navigate · Space to toggle · Esc to cancel\n")
        for status in ("blocked", None, {"state": "blocked"}, "done"):
            r, o = self.meeting(menu, status=status)
            self.assertIsNone(r.prompt_now(o), f"{status}: the first sighting is not yet held")
            r, o = self.meeting(menu, status=status, held_for=run.HELD_S + 1)
            self.assertIn("held on for", r.prompt_now(o)["where"], status)
            self.assertIn("in /clone", r.prompt_now(o)["where"])
        r, o = self.meeting("● Working on it\n", status="working", held_for=run.HELD_S + 1)
        self.assertIsNone(r.prompt_now(o))
        self.assertEqual(r.held_since, {}, "an agent that is working again is no longer held")

    def test_what_runs_in_a_terminal_is_read_from_its_foreground_too(self):
        self.assertEqual(observe.agent_name({"agent": "claude-code"}), "claude-code")
        self.assertEqual(observe.agent_name({"foreground": {"name": "claude", "argv": ["claude"]}}), "claude")
        self.assertIsNone(observe.agent_name({"state": "live"}))
        self.assertTrue(observe.is_plain_shell({"foreground": {"name": "zsh"}}))
        self.assertTrue(observe.is_plain_shell({"agent": "bash"}))
        self.assertFalse(observe.is_plain_shell({"foreground": {"name": "claude"}}))
        self.assertFalse(observe.is_plain_shell({"state": "live"}), "a terminal hc says nothing of is looked at")
        # a shell still running the agent's launch command (Fish keeps `fish -ic "claude; ..."` in front) is not plain
        for argv in (["fish", "-ic", "claude; exec fish -i"], ["/usr/bin/zsh", "-ic", '"$@"; exec "$0" -i'], ["sh", "-c", "x"]):
            self.assertFalse(observe.is_plain_shell({"foreground": {"name": argv[0].rsplit("/", 1)[-1], "argv": argv}}), argv)
        for argv in (["fish", "-i"], ["-zsh"], ["bash", "-l"], ["zsh"]):
            self.assertTrue(observe.is_plain_shell({"foreground": {"name": "zsh", "argv": argv}}), argv)

    def test_a_blocked_status_in_the_newer_shape_is_read_too(self):
        self.assertEqual(observe.status_of({"status": {"state": "blocked"}}), "blocked")
        self.assertEqual(observe.status_of({"status": "working"}), "working")

    def test_the_report_names_a_prompt_stop_and_keeps_it_red(self):
        o = seen("mvp", stopped_on_prompt={"where": "t4 shows a prompt", "cards": []})
        o.result = setups.BY_NAME["mvp"]["judge"](o)
        self.assertEqual(report.verdict(o), "STOPPED ON A PROMPT")
        self.assertEqual(report._cls(report.verdict(o)), "bad")

    def test_no_prompt_no_stop(self):
        r, o = self.meeting("● Working on it\n", status="working")
        self.assertIsNone(r.prompt_now(o))


class Cards(unittest.TestCase):
    """Open question and permission cards, as the runner reads them from the service's chat-asks folder: it answers none."""
    def drive(self, *cards):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "data", "chat-asks", "req"))
        for name, ti, tn in cards:
            with open(os.path.join(d, "data", "chat-asks", "req", name + ".json"), "w") as f:
                json.dump({"tool_name": tn, "tool_input": ti}, f)
        r = run.Run.__new__(run.Run)
        r.svc, r.assistant_ids, r.held_since, r.unread = type("S", (), {"app": d})(), {"t1"}, {}, {}
        r.own_terminals = lambda: [{"address": "t2", "id": "w2", "cwd": "/clone"}]
        r.person = None   # the runner has no answering path: a call on it would fail the test
        o = observe.Observed(setups.BY_NAME["mvp"])
        return r, o, r.open_card(o)

    ASK = {"questions": [{"question": "Which file?", "options": [{"label": "a.py (Recommended)"}]}]}

    def test_any_open_card_of_the_assistant_stops_the_run_and_is_never_answered(self):
        r, o, prompt = self.drive(("t1.1", self.ASK, "AskUserQuestion"))
        self.assertIn("a card of t1: Which file?", prompt["where"])
        self.assertEqual([(q["text"], q["answer"]) for q in o.questions], [("Which file?", None)])

    def test_a_card_about_an_agents_prompt_stops_it_the_same_way(self):
        card = {"questions": [{"question": "Pick one", "options": [{"label": "Default"}],
                               "header": "Codex is waiting at Select Model and Effort"}]}
        self.assertIsNotNone(self.drive(("t1.1", card, "AskUserQuestion"))[2])

    def test_a_workers_own_card_and_a_permission_card_stop_it_too(self):
        prompt = self.drive(("t2.1", {"command": "npm test"}, "Bash"))[2]
        self.assertIn("a card of t2: Bash: npm test", prompt["where"])
        self.assertEqual((prompt["address"], prompt["cwd"]), ("t2", "/clone"))

    def test_a_card_already_answered_or_of_another_setup_is_not_open(self):
        self.assertIsNone(self.drive(("t9.1", self.ASK, "AskUserQuestion"))[2])

    def test_the_runner_has_no_way_to_answer(self):
        self.assertFalse(hasattr(run.Run, "answer_cards"))
        self.assertFalse(hasattr(run.Person, "answer"))


class HeldCommand(unittest.TestCase):
    """Layer 11b: a command the guard held for the developer from one of the setup's agents stops the run as a prompt
    (an open source prompt row in the throwaway store's .need-rows.json); another's, or one cleared, doesn't."""
    def look(self, rows):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "data", "chat-asks", "req"))
        with open(os.path.join(d, ".need-rows.json"), "w") as f:
            json.dump({"v": 1, "needs": rows}, f)
        r = run.Run.__new__(run.Run)
        r.svc, r.assistant_ids, r.held_since, r.unread = type("S", (), {"app": d, "store": d})(), {"t1"}, {}, {}
        r.own_terminals = lambda: [{"address": "t2", "id": "w2", "cwd": "/clone"}]
        return r.open_card(observe.Observed(setups.BY_NAME["mvp"]))

    def test_a_held_command_of_ours_stops_the_run(self):
        row = {"id": "prompt:t2:aa", "source": "prompt", "why": "Run `hc server restart` yourself?", "terminal": "t2",
               "command": "hc server restart"}
        got = self.look([row])
        self.assertEqual((got["address"], got["cwd"]), ("t2", "/clone"))
        self.assertIn("held running `hc server restart`", got["where"])
        self.assertIsNone(self.look([{**row, "terminal": "t7"}]), "another setup's agent")
        self.assertIsNone(self.look([{**row, "outcome": {"how": "cleared", "at": 1}}]), "left by the developer")
        self.assertIsNone(self.look([{**row, "source": "alert"}]), "an agent's own alert is no prompt")

    # Layer 11c: the held command's card reaches the page in snapshot.alerts (service/push.ts agentAlerts: prompt true,
    # its row's id prompt:<terminal>:<hash>), never in snapshot.needs, so the stop's card check reads both
    HELD = {"id": "prompt:t2:aa", "prompt": True, "title": "Fix login · Run `hc server restart` yourself?",
            "what": "Run `hc server restart` yourself?", "body": "Recommended: run it only if you asked for exactly this",
            "command": "hc server restart", "task": "E-1", "notify": True, "at": 5}
    STOP = {"where": "t2 was held running `hc server restart`", "address": "t2", "cwd": "/clone",
            "text": "Run `hc server restart` yourself?"}

    def test_the_held_commands_card_is_read_where_it_arrives(self):
        got = observe.card_on_screen_wait({"needs": [], "alerts": [self.HELD]}, self.STOP)
        self.assertTrue(got["needs_you"] and got["names_prompt"] and got["says_where"], got)
        self.assertIn("hc server restart", got["text"])
        for wrong in ({**self.HELD, "id": "prompt:t20:aa"}, {**self.HELD, "id": "vmb/prompt:t2:aa"},
                      {**self.HELD, "prompt": None}, {**self.HELD, "id": "t2.1.2"}):
            self.assertFalse(observe.card_on_screen_wait({"needs": [], "alerts": [wrong]}, self.STOP)["needs_you"], wrong)
        # another machine's terminal is named with its machine, and so is its row's id
        there = {**self.STOP, "address": "vmb/t2"}
        self.assertTrue(observe.card_on_screen_wait({"alerts": [{**self.HELD, "id": "vmb/prompt:t2:aa"}]}, there)["needs_you"])

    def test_a_stop_on_a_held_command_finds_its_card_with_no_needs_at_all(self):
        """The run's own stop: a snapshot that carries only alerts still shows the card, so no "stalled silently"."""
        r = run.Run.__new__(run.Run)
        r.snapshot = lambda: {"alerts": [self.HELD]}
        o = observe.Observed(setups.BY_NAME["mvp"])
        with mock.patch.object(run, "PROMPT_CARD_S", 1), mock.patch.object(run, "POLL_S", 0):
            r.stop_on_prompt(o, dict(self.STOP))
        [card] = o.stopped_on_prompt["cards"]
        self.assertTrue(card["needs_you"] and card["names_prompt"], card)
        self.assertFalse([p for p in o.problems if "stalled silently" in str(p)], o.problems)


class Reading(unittest.TestCase):
    def test_codexs_hooks_review_is_seen_by_its_heading_or_its_choices(self):
        for s in ("  Hooks need review\n  1 hook is new or changed.\n", "› 1. Review hooks\n  2. Trust all and continue\n"):
            self.assertEqual(observe.prompt_on(s), "Codex's hooks review screen")
        # ordinary output that merely says the words is no prompt
        for s in ("● I'll review hooks before committing, then trust all and continue the loop.\n", "Review hooks only\n",
                  "The Hooks need review comment was removed\n"):
            self.assertIsNone(observe.prompt_on(s), s)

    def test_claude_trust_prompt_is_seen(self):
        s = "Do you trust the files in this folder?\n❯ 1. Yes, I trust this folder\n  2. No, exit\n"
        self.assertEqual(observe.prompt_on(s), "Claude Code's folder-trust prompt")
        self.assertEqual(observe.prompt_on("Do you want to run this command?\n❯ 1. Yes\n  2. No"), "a permission prompt")
        self.assertIsNone(observe.prompt_on("● Working on the task\n  esc to interrupt\n"))

    def test_codex_trust_screen_is_seen(self):
        s = "  Trust this folder? Codex can read, edit, and run files here.\n› 1. Trust and continue\n  2. Back\n"
        self.assertEqual(observe.prompt_on(s), "Codex's folder-trust screen")
        self.assertTrue(observe.codex_trust(s))
        old = "Do you trust the contents of this directory?\n› 1. Yes, continue\n  2. No, quit\n"
        self.assertTrue(observe.codex_trust(old))
        self.assertFalse(observe.codex_trust("Do you trust the files in this folder?\n❯ 1. Yes, I trust this folder\n"))

    def test_the_needs_you_card_must_be_for_the_observed_prompt_and_place(self):
        # the service's snapshot: a card is linked to its terminal by its id (scr-<address>-<n>, or the ask's
        # <address>.<began>.<pid>) or by question.terminalChat, never by what its words say
        bash = {"where": "a card of t7: Bash: npm test", "address": "t7", "cwd": "/clone", "text": "Bash: npm test"}
        card = lambda id, title, **q: {"id": id, "chat": "E-1/worker", "task": "E-1", "question": {"title": title, **q}}
        snap = lambda *needs: {"needs": list(needs)}
        right = observe.card_on_screen_wait(snap(card("t7.1.99", "Run: npm test")), bash)
        self.assertTrue(right["needs_you"] and right["names_prompt"] and right["says_where"])
        self.assertTrue(observe.card_on_screen_wait(snap(card("scr-t7-3", "Run: npm test")), bash)["says_where"])
        self.assertTrue(observe.card_on_screen_wait(snap(card("x", "Run: npm test", terminalChat="t:t7")), bash)["says_where"])
        other = observe.card_on_screen_wait(snap(card("t7.1.99", "A model prompt")), bash)
        self.assertFalse(other["names_prompt"])
        for wrong in (card("scr-t70-1", "Run: npm test"), card("t8.1.2", "Run: npm test"), card("x", "Run: npm test", terminalChat="t:t70"),
                      card("x", "Run: npm test waits in t7", screen="in t7's terminal"), card("scr-t7x-1", "npm test")):
            self.assertFalse(observe.card_on_screen_wait(snap(wrong), bash)["needs_you"], wrong)
        none = observe.card_on_screen_wait(snap(), bash)
        self.assertFalse(none["needs_you"] or none["says_where"])
        self.assertEqual(observe.need_words(card("x", "Trust this folder?", choices=[{"label": "Yes"}])), "Trust this folder? · Yes")

    def test_a_card_that_shows_a_folder_counts_by_the_folder_the_service_matched_it_to(self):
        """dmalis/shepherdr#861: the folder a trust card shows is read by the service's one matcher (trust-tip.ts), which
        names the asker's folder in full as `trust.matched`; the runner compares only that with the terminal's folder."""
        clone = "/slots/one/e2e-hands-off"
        trust = {"id": "scr-t7-1", "chat": "E-1/worker", "question": {"title": "Trust this folder?"}}
        prompt = {"address": "t7", "cwd": clone}
        card = lambda **t: {**trust, "question": {**trust["question"], "trust": {"cli": "Codex", **t}}}
        self.assertTrue(observe.need_is_for(card(folder="/slots/…/e2e-hands-off", matched=clone), prompt))
        self.assertFalse(observe.need_is_for(card(folder=clone), prompt), "a folder the service placed in none of its own")
        self.assertFalse(observe.need_is_for(card(folder=clone, matched="/other/slot/e2e-hands-off"), prompt))
        # with no folder known for the terminal, the link alone says it
        self.assertTrue(observe.need_is_for(card(folder=clone), {"address": "t7"}))

    def test_a_sign_in_card_names_its_own_terminal_and_its_chat_only_while_routed_there(self):
        prompt = {"address": "t7"}
        card = lambda chat, **login: {"id": "login-1", "chat": chat, "question": {"title": "Sign in to Codex", "login": login}}
        self.assertTrue(observe.need_is_for(card("p:sp1", terminal="t:t7", address="t7"), prompt))
        self.assertTrue(observe.need_is_for(card("E-1/worker", terminal="E-1/worker", address="t7"), prompt))
        self.assertFalse(observe.need_is_for(card("E-1/worker", terminal="E-1/worker", address="t8"), prompt))
        self.assertFalse(observe.need_is_for(card("E-1/worker", terminal="E-1/worker"), prompt), "no terminal of its own")
        self.assertFalse(observe.need_is_for(card("E-1/worker", terminal="t:t9", address="t7"), prompt), "opens another terminal")

    def test_the_developers_accept_is_the_needs_modules_answer_and_a_merge(self):
        snap = lambda accept: {"tasks": [{"id": "E-1"}], "asked": {"accept": accept}}
        self.assertEqual(observe.developers_accept(snap({"E-1": {"holds": ["vision"], "does": "merge"}}), "E-1")["holds"], ["vision"])
        self.assertIsNone(observe.developers_accept(snap({"E-1": {"holds": ["merge-accept"], "does": "close"}}), "E-1"))
        self.assertIsNone(observe.developers_accept(snap({}), "E-1"))
        self.assertIsNone(observe.developers_accept({}, "E-1"), "a snapshot that couldn't be read answers nothing")
        self.assertIsNone(observe.developers_accept(snap({"E-1": {"does": "merge"}}), None))

    def test_a_blocked_screen_says_its_question_not_its_banner(self):
        s = "▐▛███▜▌ Claude Code\n Sonnet\n❯ Please add\n─────\n ☐ Codex trust\n│ Let Codex trust it?\n❯ 1. Trust it\n  2. No\n"
        self.assertTrue(observe.blocked_head(s).startswith("☐ Codex trust Let Codex trust it?"))

    def test_an_agents_own_menu_blocks_it_even_when_hc_says_done(self):
        menu = ("● I added the task.\n  Teach auto mode about your environment?\n  ❯ Also scan shell history     on\n"
                "    Continue\n  ↑/↓ to navigate · Space to toggle · Esc to cancel\n")
        self.assertTrue(observe.menu_open(menu))
        self.assertFalse(observe.menu_open("● Done.\n╭────╮\n│ > │\n╰────╯\n  ? for shortcuts\n"))

    def test_the_snapshot_names_a_task_by_its_ref_in_id(self):
        # today's snapshot rows carry the ref as `id` and no `ref` or `key`: the API's accept, evidence and close take it
        rows = [{"id": "EEC-1", "state": "needs"}, {"id": "EEHO-1", "state": "needs"}]
        self.assertEqual(observe.task_row_id(rows, "EEHO-1"), "EEHO-1")
        self.assertEqual(observe.task_row_id([{"id": "t9", "ref": "EEHO-1"}], "EEHO-1"), "t9")
        self.assertIsNone(observe.task_row_id(rows, "EEM-1"))
        self.assertIsNone(observe.task_row_id({"x": rows[0]}, None))

    def test_a_setup_sees_only_its_own_agents(self):
        # an earlier setup's reviewer, still on Codex's trust screen, is not the next setup's wait
        clone, wt = "/tmp/e2e-clones-x/e2e-1-careful", "/home/p/.local/share/shepherdr/worktrees/e2e-1-careful"
        mine = [clone, wt]
        self.assertTrue(observe.ours({"cwd": clone}, mine))
        self.assertTrue(observe.ours({"cwd": wt + "/task-mul"}, mine))
        self.assertFalse(observe.ours({"cwd": "/home/p/.local/share/shepherdr/worktrees/e2e-1-hands-off/task-sub"}, mine))
        self.assertFalse(observe.ours({"cwd": clone + "-other"}, mine))
        self.assertFalse(observe.ours({}, mine))

    def test_a_throwaway_services_worktrees_are_the_setups_too(self):
        # a throwaway service keeps task worktrees in its own data folder, not the account's: its reviewer is ours
        svc = "/var/tmp/x/shep-svc-1/shepherdr/data/worktrees"
        mine = observe.setup_folders("/var/tmp/x/e2e-clones-1/e2e-1-careful", [svc, "/home/p/.local/share/shepherdr/worktrees"])
        self.assertTrue(observe.ours({"cwd": svc + "/e2e-1-careful/task-add-mul"}, mine))
        self.assertTrue(observe.ours({"cwd": "/var/tmp/x/e2e-clones-1/e2e-1-careful"}, mine))
        self.assertFalse(observe.ours({"cwd": svc + "/e2e-1-hands-off/task-sub"}, mine))

    def test_fingerprint_matches_the_same_question_asked_again(self):
        self.assertEqual(observe.fingerprint("Merge it on its own? (1)"), observe.fingerprint("merge it on its own?"))
        self.assertNotEqual(observe.fingerprint("Merge it?"), observe.fingerprint("Review it?"))

    def test_waits_on_the_person_is_the_needs_modules_answer(self):
        snap = lambda person: {"tasks": [{"id": "E-1"}], "asked": {"person": person}}
        held = snap({"E-1": [{"source": "hold", "hold": "ask-first", "why": "Ask me first: a reviewer named division."}]})
        self.assertEqual(observe.person_wait(held, "E-1"), (True, "Ask me first: a reviewer named division."))
        self.assertEqual(observe.person_wait(snap({}), "E-1"), (False, None), "no need of the person's: no wait on them")
        self.assertEqual(observe.person_wait({}, "E-1"), (False, None), "a snapshot that couldn't be read answers nothing")
        self.assertFalse(hasattr(observe, "waits_on_person"), "the runner reads no wait from a task's words")

    def test_a_prompt_must_show_under_needs_you_with_where(self):
        p = {"where": "t4 (reviewer) shows Codex's folder-trust screen in /clone", "address": "t4", "cwd": "/clone",
             "text": "Codex's folder-trust screen Trust this folder?"}
        card = lambda title: {"needs": [{"id": "scr-t4-1", "chat": "E-1/reviewer", "question": {"title": title}}]}
        silent = {"from": 10, "cards": [observe.card_on_screen_wait({"needs": []}, p)]}
        self.assertIn("stalled silently", observe.screen_prompt_findings(silent)[0][0])
        vague = {"from": 10, "cards": [observe.card_on_screen_wait(card("Waiting"), p)]}
        self.assertIn("didn't name the prompt", observe.screen_prompt_findings(vague)[0][0])
        good = {"from": 10, "cards": [
            observe.card_on_screen_wait({"needs": []}, p),
            observe.card_on_screen_wait(card("Codex asks you to trust this folder"), p)]}
        self.assertEqual(observe.screen_prompt_findings(good), [])
        self.assertTrue(good["card"]["needs_you"])
        self.assertEqual(observe.screen_prompt_findings({"from": 1})[0][1], "no card read while it was open")

    def test_reviewer_option(self):
        self.assertEqual(run.reviewer_arg("claude:sonnet"), {"agent": "claude", "model": "sonnet"})
        self.assertEqual(run.reviewer_arg("codex:gpt-6-luna:low"), {"agent": "codex", "model": "gpt-6-luna", "effort": "low"})
        for bad in ("claude", "cursor:x", "codex::low"):
            with self.assertRaises(Exception):
                run.reviewer_arg(bad)

    def test_the_runner_sets_no_trust_for_any_agent(self):
        rv = {"agent": "codex", "model": "gpt-6-luna", "effort": "low"}
        self.assertNotIn("codex_trust_tasks", run.everywhere(rv)["agents"])
        self.assertEqual(run.everywhere(rv)["reviewer"], rv)
        self.assertIs(run.everywhere(rv)["agents"]["feedback"], False)
        self.assertNotIn("codex_trust_tasks", run.EVERYWHERE["agents"])
        with open(run.__file__) as f:
            self.assertNotIn("--trust-codex", f.read())

    def test_main_breaks_runs_once_the_red_hold_is_built(self):
        # slice 3a landed as shepherdr_task/main_breaks.py (#760): its hold's words there mean main-breaks runs
        with tempfile.TemporaryDirectory() as tree:
            self.assertFalse(run.red_hold_built(tree))
            pkg = os.path.join(tree, "mods", "tasks", "bin", "shepherdr_task")
            os.makedirs(pkg)
            with open(os.path.join(pkg, "main_breaks.py"), "w") as f:
                f.write('WAIT = "Waits: main is red since 14:05 (check)"\n')
            self.assertTrue(run.red_hold_built(tree))

    def test_unproven_lines_come_from_the_hand_in_only(self):
        ev = {"evidence": {"unproven": ["The phone layout"],
                           "details": "Tests pass\n- Not reviewed: review was off",
                           "diff": "+# not tested on Windows", "prompt": "no review, land it"},
              "prompt": "Quick one, no review"}
        got = observe.unproven_lines(ev)
        self.assertIn("The phone layout", got)
        self.assertIn("Not reviewed: review was off", got)
        self.assertNotIn("Tests pass", got)
        self.assertFalse([g for g in got if "Windows" in g or "land it" in g or "Quick one" in g], got)
        self.assertEqual(observe.unproven_lines({"evidence": {"summary": "Added neg(a)"}, "prompt": "no review"}), [])

    def test_changes_for_the_timeline(self):
        self.assertEqual(observe.changes(None, {"ref": "E-1", "state": "queued"}), ["task E-1 added (queued)"])
        self.assertEqual(observe.changes({"state": "running"}, {"state": "ready", "merged": True}),
                         ["state: ready", "merged"])


class Output(unittest.TestCase):
    def test_the_report_writes_every_setup(self):
        o = seen("mvp", task="E-1", merged_at=60, unproven=["Not reviewed"], landed_pr={**GH, "number": 5},
                 evidence={"evidence": {"summary": "Added neg(a) <with> a test"}})
        o.result = setups.judge_mvp(o)
        n = seen("main-breaks", not_run="not run: slice 3a isn't on main")
        n.result = setups.judge_main_breaks(n)
        with tempfile.TemporaryDirectory() as d:
            report.write(d, [o, n], [{"what": "no required check", "evidence": "free plan"}], "x/y")
            with open(os.path.join(d, "report.md")) as f:
                md = f.read()
            with open(os.path.join(d, "findings.json"), "w") as f:
                f.write('[{"what": "a <b> problem", "ref": "Feedback abc", "setups": ["mvp"]}]')
            with open(os.path.join(report.page(d), "index.html")) as f:
                html = f.read()
        self.assertIn("class='v good'>PASS", html)
        self.assertIn("Added neg(a) &lt;with&gt; a test", html)   # the hand-in, escaped
        self.assertIn("#5 MERGED", html)                         # GitHub's record of the landing
        self.assertIn("a &lt;b&gt; problem", html)
        self.assertIn("Feedback abc", html)
        self.assertIn("| mvp | PASS |", md)
        self.assertIn("| main-breaks | not run |", md)

    def test_the_page_says_what_moved_since_the_first_run(self):
        o = seen("hands-off", task="E-1", merged_at=60, landed_pr=GH)
        o.result = setups.judge_hands_off(o)
        with tempfile.TemporaryDirectory() as d:
            report.write(d, [o], [], "x/y")
            with open(os.path.join(d, "since.json"), "w") as f:
                f.write('{"for_you": ["Check the <hold> line"], "setups": [{"setup": "hands-off", "before": "FAIL",'
                        ' "before_why": "it didn\'t land", "moved": "the reviewer is read now"}]}')
            with open(os.path.join(report.page(d), "index.html")) as f:
                html = f.read()
        self.assertIn("<h2>For you</h2>", html)
        self.assertIn("Check the &lt;hold&gt; line", html)
        self.assertIn("<h2>Since the first run</h2>", html)
        row = html[html.index("<h2>Since the first run</h2>"):]
        self.assertIn("class='v bad'>FAIL</span>", row)      # before
        self.assertIn("class='v good'>PASS</span>", row)     # this run's own verdict
        self.assertIn("the reviewer is read now", row)
        self.assertLess(html.index("For you"), html.index("<table"))   # first on the page

    def test_the_page_ends_with_what_is_not_proven(self):
        o = seen("hands-off", task="E-1", merged_at=60, landed_pr=GH)
        o.result = setups.judge_hands_off(o)
        with tempfile.TemporaryDirectory() as d:
            report.write(d, [o], [], "x/y")
            with open(os.path.join(d, "since.json"), "w") as f:
                f.write('{"for_you": ["x"], "not_proven": ["mvp\'s <hand-in>"]}')
            with open(os.path.join(report.page(d), "index.html")) as f:
                html = f.read()
        self.assertIn("<h2>Not proven</h2>", html)
        self.assertIn("mvp's &lt;hand-in&gt;", html)
        self.assertGreater(html.index("Not proven"), html.index("<h2>Each setup</h2>"))   # last on the page

    def test_two_runs_make_one_report_in_the_setups_order(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, out = (os.path.join(d, x) for x in "abo")
            first, again = seen("careful", task="E-1"), seen("careful", task="E-2")
            first.result, again.result = (False, "driver"), (True, "ok")
            report.write(a, [seen("hands-off", task="H-1"), first], [], "x/y")
            report.write(b, [seen("mvp", task="M-1"), again], [], "x/y")
            report.combine(out, [a, b], "careful was run again")
            with open(os.path.join(out, "report.json")) as f:
                data = __import__("json").load(f)
        self.assertEqual([s["setup"] for s in data["setups"]], ["hands-off", "careful", "mvp"])
        self.assertEqual(data["setups"][1]["task"], "E-2")
        self.assertIn("careful was run again", [n["what"] for n in data["notes"]])

    def test_a_run_under_another_setting_is_shown_beside_never_as_the_verdict(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, out = (os.path.join(d, x) for x in "abo")
            off, on = seen("careful", task="E-1"), seen("careful", task="E-2")
            off.result, on.result = (False, "no review was recorded"), (True, "ok")
            report.write(a, [off], [], "x/y")
            report.write(b, [on], [], "x/y")
            report.combine(out, [a], diagnostic=[b], diagnostic_note="Trust task folders on")
            with open(os.path.join(out, "report.json")) as f:
                data = __import__("json").load(f)
            with open(os.path.join(out, "proof", "index.html")) as f:
                html = f.read()
        self.assertEqual([s["task"] for s in data["setups"]], ["E-1"])               # the verdict stays the first
        self.assertEqual([s["task"] for s in data["diagnostic"]["setups"]], ["E-2"])  # the other kept whole
        table = html[:html.index("<h2>Each setup</h2>")]
        self.assertIn("class='v bad'>FAIL", table)
        self.assertNotIn("class='v good'>PASS", table)
        other = html[html.index("Trust task folders on"):]
        self.assertIn("Task E-2", other)                                              # its own evidence

    def test_the_page_names_the_shepherdr_it_tested(self):
        with tempfile.TemporaryDirectory() as d:
            report.write(d, [seen("mvp", task="M-1")], [], "x/y", source="abc1234 (main, its check green)")
            with open(os.path.join(d, "proof", "index.html")) as f:
                html = f.read()
            out = os.path.join(d, "o")
            report.combine(out, [d])
            with open(os.path.join(out, "report.json")) as f:
                combined = __import__("json").load(f)
        self.assertIn("Shepherdr tested: abc1234 (main, its check green)", html)
        self.assertEqual(combined["source"], "abc1234 (main, its check green)")

    def test_the_run_names_its_commit_and_main_under_it(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            git = lambda *a: subprocess.run(["git", "-C", d, *a], capture_output=True, text=True, check=True).stdout.strip()
            git("init", "-q")
            for msg in ("base", "harness"):
                git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", msg)
                if msg == "base":
                    git("update-ref", "refs/remotes/origin/main", "HEAD")
            base, head = git("rev-parse", "--short=9", "origin/main"), git("rev-parse", "--short=9", "HEAD")
            self.assertEqual(run.tested_source(d), f"{head}, on main's {base}")
            open(os.path.join(d, "x.py"), "w").close()
            self.assertEqual(run.tested_source(d), f"{head}, on main's {base}, with changes not committed")
            self.assertIsNone(run.tested_source(os.path.join(d, "not-a-repo")))

    def test_combining_judges_old_runs_again(self):
        with tempfile.TemporaryDirectory() as d:
            a, out = os.path.join(d, "a"), os.path.join(d, "o")
            old = seen("careful", task="E-1", reviewed=True, waited_for_person=True, accepted=True, merged_at=90,
                       waits=[{"from": 40, "on": "person", "why": "Ready, not merging on its own (Ready)"}],
                       person_actions=[{"at": 60, "what": "Accept"}])
            old.result = (True, "it waited visibly for the person's Accept and landed on it")
            report.write(a, [old], [], "x/y")
            report.combine(out, [a])
            with open(os.path.join(out, "report.json")) as f:
                s = __import__("json").load(f)["setups"][0]
        self.assertFalse(s["result"]["pass"])
        self.assertTrue(s["result_then"]["pass"])

    def test_a_refused_answer_shows_as_proposed_and_refused(self):
        self.assertEqual(report._answer({"proposed": "Yes", "answer": None, "refused": "{}"}), "proposed Yes, refused")
        self.assertEqual(report._answer({"answer": "Yes"}), "Yes")


if __name__ == "__main__":
    unittest.main()
