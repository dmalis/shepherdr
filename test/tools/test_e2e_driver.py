"""The e2e runner's setup driver, a whole setup run on fakes (dmalis/shepherdr#861, R's second part).

`Run.run_setup` plays one setup from the person's first words to its verdict. These tests run that real loop and judge on a
world of fakes: a clock that advances when the run sleeps, an hc whose terminals and screens a script changes, a service
whose task list a script changes, the person's API. What they check is what the report would say, never a helper on its
own: the gaps a Codex fix-check found in part 1 are gaps of the loop (when a setup may end, which agents it looks at, whose
card it reads), so only the loop shows them closed. Nothing here starts an agent, a service, hc or touches GitHub."""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)

sys.path.insert(0, os.path.join(ROOT, "test", "e2e"))
import observe  # noqa: E402
import person as person_mod  # noqa: E402
import report  # noqa: E402
import run  # noqa: E402
import setups  # noqa: E402

GH = {"state": "MERGED", "head_matches": True, "checks": "success", "number": 7}
TRUST = "Do you trust the files?\n❯ 1. Yes, I trust this folder\n  2. No, exit\n"
HOOKS = "  Hooks need review\n  1 hook is new or changed.\n\n› 1. Review hooks\n  2. Trust all and continue\n"
MENU = ("● I added the task.\n  Teach auto mode about your environment?\n  ❯ Also scan shell history     on\n"
        "    Continue\n  ↑/↓ to navigate · Space to toggle · Esc to cancel\n")
BUSY = "● Working on it\n  esc to interrupt\n"


class FakeTime:
    """A clock that moves only when the run sleeps, and lets the world change at its seconds."""
    def __init__(self, world):
        self.world, self.now = world, 1_800_000_000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        if self.now - self.world.start > 3 * 3600:
            raise AssertionError("the run was still going after three hours of fake time")
        self.world.step()

    strftime = staticmethod(__import__("time").strftime)


class World:
    """What the run sees of the throwaway: terminals and screens (hc), the task (list and store), the person's API."""
    def __init__(self, name):
        self.setup = setups.BY_NAME[name]
        self.tmp = tempfile.mkdtemp()
        self.clock = FakeTime(self)
        self.start = self.clock.now
        self.events, self.terms, self.screens, self.unreadable, self.others = [], {}, {}, set(), []
        self.hc_calls, self.api, self.task, self.raw = [], [], None, {}
        self.slot_root = os.path.join(self.tmp, "slot")
        self.clone = os.path.join(self.slot_root, "e2e-" + name)
        os.makedirs(self.clone)
        os.makedirs(os.path.join(self.tmp, "store"))
        self.terminal("t1", "assistant", assistant=True)

    # ---- the script
    def at(self, seconds, fn):
        self.events.append([seconds, fn])

    def step(self):
        for ev in self.events:
            if ev[0] is not None and self.clock.now - self.start >= ev[0]:
                ev[0] = None
                ev[1](self)

    def terminal(self, addr, template="worker", screen=BUSY, status="working", assistant=False, **extra):
        self.terms[addr] = {"address": addr, "id": "i" + addr, "state": "live", "cwd": self.clone, "template": template,
                            "agent": "claude-code", "status": status, "_assistant": assistant, **extra}
        self.screens[addr] = screen

    def drop_key(self, addr, key):
        self.terms[addr].pop(key, None)

    def add_task(self, **kw):
        self.task = {"ref": "E-1", "key": "E-1", "id": "E-1", "title": "Add sub", "state": "running",
                     "status_text": "Working", "created": self.clock.now, **kw}
        self.raw = {"id": 1}
        self.write_raw()

    def update(self, raw=None, **kw):
        self.task.update(kw)
        self.raw.update(raw or {})
        self.write_raw()

    def write_raw(self):
        with open(os.path.join(self.tmp, "store", "x-" + os.path.basename(self.clone) + ".json"), "w") as f:
            json.dump({"tasks": [self.raw]}, f)

    # ---- the boundaries the run reaches out through
    def hc(self, *args, **kw):
        self.hc_calls.append(args)
        if args[0] == "ls":
            rows = [{k: v for k, v in t.items() if not k.startswith("_")} for t in self.terms.values()
                    if "--label" not in args or t["_assistant"]]
            return types.SimpleNamespace(stdout=json.dumps({"terminals": rows}), returncode=0)
        if args[0] == "read":
            if args[1] in self.unreadable:
                return types.SimpleNamespace(stdout="", returncode=1)
            return types.SimpleNamespace(stdout=self.screens[args[1]], returncode=0)
        raise AssertionError(f"the run called hc {args}: it may only list and read")

    def tasks_cmd(self, folder, *args, timeout=120):
        out = {"tasks": ([self.task] if self.task else []) + self.others} if args[0] == "list" else {}
        return types.SimpleNamespace(stdout=json.dumps(out), returncode=0)

    def person_call(self, method, path, body=None, timeout=60):
        self.api.append((method, path, body))
        if path == "/api/spaces":
            return {"place": {"id": "sp1"}}
        if path.startswith("/api/chat"):
            return {"messages": []}
        kind = (body or {}).get("type")
        return {"send-state": {"state": "delivered"},
                "evidence": {"evidence": {"summary": "Added sub", "details": "- Not reviewed: no review ran"}}}.get(kind, {"ok": True})

    def action_types(self):
        return [b.get("type") for m, p, b in self.api if p == "/api/action"]

    # ---- the run, built on those
    def make_run(self):
        """The real Run, built by its own constructor over a fake throwaway service, slot and scratch repo."""
        app = os.path.join(self.tmp, "app")
        os.makedirs(app)
        svc = types.SimpleNamespace(hc=self.hc, app=app, store=os.path.join(self.tmp, "store"), shep=self.tmp, token="tok",
                                    settings=os.path.join(self.tmp, "settings.json"), port=1, token_file=lambda: "tok")
        slot = types.SimpleNamespace(root=self.slot_root, worktrees=os.path.join(self.slot_root, "worktrees"),
                                     clone=lambda n: os.path.join(self.slot_root, "e2e-" + n))
        repo = types.SimpleNamespace(url="u", landed=lambda n, sha: dict(GH))
        with mock.patch("throwaway.Service", return_value=svc), mock.patch.object(run.slots, "record_throwaway"), \
                mock.patch.object(run.slots, "folders_in", return_value=[]), mock.patch.object(run, "tested_source", return_value=None):
            r = run.Run([self.setup], self.tmp, slot, repo=repo)
        r.person = person_mod.Person(1, "tok", app)
        r.person.call = self.person_call
        r.task, r.snapshot = self.tasks_cmd, lambda: {"tasks": [{"id": "E-1"}]} if self.task else {}
        return r

    def play(self, setup=None):
        """The whole setup, as run.py plays it. -> (observed, run)."""
        r = self.make_run()
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(run, "time", self.clock), \
                mock.patch.object(observe, "time", self.clock), \
                mock.patch.object(run.slots, "ready_clone", lambda folder, url: "a" * 40):
            o = r.run_setup(setup or self.setup)
        self.run = r
        return o, r

    def hands_off_flow(self, ready=40, merged=60):
        """A task that is added, ready and merged by itself, with the Assistant running throughout."""
        self.at(15, lambda w: w.add_task())
        self.at(ready, lambda w: w.update(state="ready", status_text="Ready"))
        self.at(merged, lambda w: w.update(raw={"merged": True, "pr": {"number": 7, "head_sha": "abc"}}, state="done",
                                           merged=True))


def verdict(o):
    return setups.verdict_word(o.result)


class AWholeSetup(unittest.TestCase):
    def test_a_clean_run_passes_and_touches_nothing_but_the_service(self):
        w = World("hands-off")
        w.hands_off_flow()
        o, r = w.play()
        self.assertEqual((verdict(o), o.result[1]), ("PASS", "it landed with no person action"))
        self.assertLessEqual(set(w.action_types()), {"send", "send-state", "evidence"})
        self.assertEqual({c[0] for c in w.hc_calls}, {"ls", "read"})
        self.assertEqual(o.unresolved, [])


class ADialogOpensAfterTheMerge(unittest.TestCase):
    """Gap 1: the merge, then a blocked dialog: the setup used to end 60 s after the merge, before the 90 s hold."""
    def test_a_blocked_dialog_after_the_merge_is_waited_out_and_stops_the_run(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(70, lambda w: w.terminal("t2", screen=MENU, status="blocked"))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("t2", o.stopped_on_prompt["where"])
        self.assertEqual({c[0] for c in w.hc_calls}, {"ls", "read"}, "nothing answered it")

    def test_a_dialog_that_closes_before_its_hold_is_no_stop_and_the_run_then_passes(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(70, lambda w: w.terminal("t2", screen=MENU, status="blocked"))
        w.at(100, lambda w: w.terminal("t2", screen=BUSY, status="working"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")


class ATerminalWithNoAgentField(unittest.TestCase):
    """Gap 2 and 3: real hc terminals carry the agent as their foreground, not as a top-level field."""
    def terminal_as_hc_has_it(self, w, screen, status, foreground):
        w.terminal("t2", screen=screen, status=status, foreground={"name": foreground})
        w.drop_key("t2", "agent")

    def test_a_blocked_claude_with_no_agent_field_is_held_and_stops_the_run(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.terminal_as_hc_has_it(w, MENU, {"state": "blocked"}, "claude"))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("a screen it is held on", o.stopped_on_prompt["where"])

    def test_claudes_trust_prompt_with_no_agent_field_stops_at_once(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.terminal_as_hc_has_it(w, TRUST, "idle", "claude"))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("Claude Code's folder-trust prompt", o.stopped_on_prompt["where"])

    def test_codexs_hooks_review_screen_with_a_null_status_stops_the_run(self):
        for status in (None, {"app": "codex", "state": None}):
            w = World("hands-off")
            w.hands_off_flow()
            w.at(20, lambda w: self.terminal_as_hc_has_it(w, HOOKS, status, "codex"))
            o, r = w.play()
            self.assertEqual(verdict(o), "STOPPED ON A PROMPT", status)
            self.assertIn("Codex's hooks review screen", o.stopped_on_prompt["where"])

    def test_a_plain_shell_in_the_clone_is_no_agent_and_never_stops_the_run(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.terminal_as_hc_has_it(w, "$ \n", None, "zsh"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")


class TheCardThatNamesThePrompt(unittest.TestCase):
    """Gap 4: a Needs-you card counts only when it is for the terminal that holds the prompt."""
    def stopped_with(self, *cards):
        """A run whose t7 shows Claude's trust prompt, with one task per card text the task list shows."""
        w = World("hands-off")
        w.at(15, lambda w: w.add_task(state="need", needs=cards[0]))
        w.at(16, lambda w: w.others.extend({**w.task, "ref": f"E-{i}", "needs": text, "created": w.clock.now}
                                           for i, text in enumerate(cards[1:], 2)))
        w.at(20, lambda w: w.terminal("t7", screen=TRUST, status="blocked"))
        o, r = w.play()
        return o

    def findings(self, o):
        return [p["what"] for p in o.problems if "Needs you" in p["what"] or "didn't name" in p["what"]]

    def test_a_card_that_names_this_terminal_is_enough(self):
        o = self.stopped_with("Claude Code's trust prompt waits for you: answer it in t7")
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertEqual(self.findings(o), [])

    def test_a_card_of_another_task_in_the_folder_does_not_count_but_the_right_one_does(self):
        o = self.stopped_with("A model prompt waits for you in t8", "Claude Code's trust prompt waits for you: answer it in t7")
        self.assertEqual(self.findings(o), [])
        o = self.stopped_with("A model prompt waits for you in t8", "Claude Code's trust prompt waits for you in e2e-hands-off")
        self.assertEqual(len(self.findings(o)), 1)

    def test_a_card_naming_only_the_folder_or_another_terminal_is_no_card_for_it(self):
        for text in ("Claude Code's trust prompt waits for you in e2e-hands-off",
                     "Claude Code's trust prompt waits for you: answer it in t70",
                     "Claude Code's trust prompt waits for you: answer it in t8"):
            o = self.stopped_with(text)
            self.assertEqual(len(self.findings(o)), 1, text)
            self.assertIn("didn't name", self.findings(o)[0], text)


class NoScriptedAccept(unittest.TestCase):
    """The runner never accepts a card for the developer: a setup whose story needs the Accept ends at that card."""
    def careful(self, merged=False):
        w = World("careful")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.update(raw={"reviews": [{"round": 1, "verdict": "passed"}]}, state="review", status_text="Review"))
        w.at(50, lambda w: w.update(state="ready", status_text="Ready", needs="Waits for your Accept",
                                    raw={"waits_why": "Merge = ask the developer first"}))
        return w

    def test_careful_ends_at_the_card_and_accepts_nothing(self):
        w = self.careful()
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertIsNone(o.result[0], "neither a pass nor a failure")
        self.assertNotIn("accept", w.action_types())
        self.assertEqual(o.person_actions, [])
        self.assertIn("closed" , " ".join(e["what"] for e in o.events), "an unmerged task is closed, as before")

    def test_ask_first_ends_at_its_hold_the_same_way(self):
        w = World("ask-first")
        w.at(15, lambda w: w.add_task())
        w.at(50, lambda w: w.update(state="ready", status_text="Ready", needs="Waits for your Accept",
                                    raw={"waits_why": "Ask me first: the change matches division"}))
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertNotIn("accept", w.action_types())

    def test_the_run_has_no_accept_of_its_own(self):
        self.assertFalse(hasattr(run.Run, "accept"))
        self.assertFalse(hasattr(person_mod.Person, "accept"))

    def test_a_ready_card_that_only_the_run_guessed_at_is_no_card_and_never_a_pass(self):
        w = World("careful")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.update(raw={"reviews": [{"round": 1, "verdict": "passed"}]}, state="ready", status_text="Ready"))
        o, r = w.play()
        self.assertFalse(o.result[0] is True)
        self.assertNotEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertNotIn("accept", w.action_types())


class AnUnresolvedPromptCheckIsNeverAPass(unittest.TestCase):
    """One rule, in the judge every setup shares."""
    def test_a_screen_that_could_not_be_read_all_run_long_is_no_pass(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: (w.terminal("t2"), w.unreadable.add("t2")))
        o, r = w.play()
        self.assertNotEqual(verdict(o), "PASS")
        self.assertTrue(o.unresolved)
        self.assertEqual(verdict(o), "PROMPT CHECK UNRESOLVED")
        out = os.path.join(w.tmp, "out")
        report.write(out, [o], [], "x/y")
        with open(os.path.join(out, "report.md")) as f:
            self.assertIn("t2's screen couldn't be read", f.read())

    def test_a_screen_that_is_read_again_in_time_resolves_the_check(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: (w.terminal("t2"), w.unreadable.add("t2")))
        w.at(30, lambda w: w.unreadable.discard("t2"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")

    def test_every_setups_judge_refuses_to_pass_over_one(self):
        o_args = dict(task="E-1", merged_at=60, landed_pr=GH, unproven=["x"], unresolved=["t2's screen couldn't be read"])
        for name, setup in setups.BY_NAME.items():
            o = observe.Observed(setup)
            for k, v in o_args.items():
                setattr(o, k, v)
            ok, why = setup["judge"](o)
            self.assertIsNot(ok, True, name)
            self.assertEqual(setups.verdict_word((ok, why)), "PROMPT CHECK UNRESOLVED", name)


class ARerunNeverInheritsAnEarlierRunsPullRequest(unittest.TestCase):
    def test_each_runs_task_branches_carry_that_runs_own_suffix(self):
        branches = []
        for _ in range(2):
            w = World("hands-off")
            w.hands_off_flow()
            o, r = w.play()
            branches.append(r.settings["repos"][w.clone]["tasks"]["branch"])
            self.assertTrue(branches[-1].startswith("task/{slug}-"))
        self.assertEqual(len(set(branches)), 2, "two runs never name a task's branch alike")


if __name__ == "__main__":
    unittest.main()
