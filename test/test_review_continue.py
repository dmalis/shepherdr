"""Later review rounds continue the reviewer (dmalis/shepherdr#1149, docs/specs/review-continue.md).

The switch tasks.review_continue is ON unless the person sets it off (Everywhere or a repo): round 2 and later resume the
session of the reviewer that gave the round before, handing it only the change since and its own last findings. Round 1,
the final check and a design round start fresh; a session that can't be resumed starts fresh and its record says why.

On test_review_records' throwaway repo, task and fakes (its setUp, reused); logs are made-up Codex rollouts."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

import test_review_records as T  # noqa: E402
from shepherdr_task import effective_settings, review_continue, review_log, review_slots, settings as settings_mod  # noqa: E402

SID = "33333333-0000-0000-0000-000000000000"   # the session id test_review_records' answer() puts in a Codex log's name
CLAUDE_SID = "5a1b2c3d-1111-2222-3333-444455556666"
FIRST = "1. major: retry breaks.\nVerdict: must fix"
SECOND = "Round 1's finding is fixed (login.txt, last line).\nVerdict: nothing to fix"


def app(dir_):
    return types.SimpleNamespace(loc={"folder": dir_}, name=lambda t: "Fix", dirty=False)


class TheSwitch(unittest.TestCase):
    """review_continue.on: on unless set off Everywhere or in a repo; a repo's other settings never turn it off."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(T.shutil.rmtree, self.dir, True)
        self.file = os.path.join(self.dir, "settings.json")
        p = mock.patch.object(settings_mod, "SETTINGS", self.file)
        p.start()
        self.addCleanup(p.stop)

    def on(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)
        return review_continue.on(app("/work/repo"), {"space": None})

    def test_on_with_nothing_set(self):
        self.assertIs(self.on({}), True)

    def test_no_settings_file_is_on_too(self):
        self.assertIs(review_continue.on(app("/work/repo"), {}), True)

    def test_a_repo_with_its_own_other_settings_still_has_it_on(self):
        # the person: "all projects, just make sure we enable it everywhere"
        self.assertIs(self.on({"repos": {"/work/repo": {"tasks": {"review_rounds": 2, "must_fix": "blocker"}}}}), True)
        self.assertIs(self.on({"everywhere": {"tasks": {"review_rounds": 3}}, "repos": {"/work/repo": {"tasks": {"review_rounds": 1}}}}), True)

    def test_it_is_declared_on_by_default_and_for_everywhere_and_a_repo_only(self):
        with open(os.path.join(ROOT, "web", "shared", "settings-schema.json")) as f:
            [row] = [r for r in json.load(f)["settings"] if r["key"] == "tasks.review_continue"]
        self.assertEqual((row["label"], row["type"], row["default"], row["scopes"]),
                         ("Later review rounds", "bool", True, ["everywhere", "repo"]))
        self.assertIs(settings_mod.DEFAULTS["tasks"]["review_continue"], True)

    def test_set_off_everywhere_or_in_the_repo(self):
        self.assertIs(self.on({"everywhere": {"tasks": {"review_continue": False}}}), False)
        self.assertIs(self.on({"repos": {"/work/repo": {"tasks": {"review_continue": False}}}}), False)

    def test_a_repos_own_on_wins_over_everywheres_off(self):
        self.assertIs(self.on({"everywhere": {"tasks": {"review_continue": False}},
                               "repos": {"/work/repo": {"tasks": {"review_continue": True}}}}), True)

    def test_settings_that_cant_be_read_never_turn_it_on_unseen(self):
        # the person may have chosen Fresh reviewer: a lost or unreadable file is not a yes
        for state in ("lost", "unreadable"):
            with mock.patch.object(effective_settings, "read", lambda state=state: effective_settings.Read({}, state)):
                self.assertIsNone(review_continue.on(app("/work/repo"), {}))

    def test_another_repos_off_is_not_this_ones(self):
        self.assertIs(self.on({"repos": {"/work/other": {"tasks": {"review_continue": False}}}}), True)


class WhatItWouldResume(unittest.TestCase):
    """review_continue.plan: the session to resume, or that the round starts fresh and why."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(T.shutil.rmtree, self.dir, True)
        self.s = app(self.dir)
        self.t = {"space": None}
        self.codex_log = os.path.join(self.dir, f"rollout-2026-12-06T10-00-00-{SID}.jsonl")
        self.claude_log = os.path.join(self.dir, f"{CLAUDE_SID}.jsonl")
        for p in (self.codex_log, self.claude_log):
            open(p, "w").close()
        self.last = {"round": 1, "head": "a" * 40, "verdict": "must_fix", "text": FIRST, "log": self.codex_log, "launch": "rv-1"}

    def plan(self, last=None, agent="codex", **kw):
        kw.setdefault("alive", lambda launch: False)
        return review_continue.plan(self.s, self.t, self.last if last is None else last, "b" * 40, agent, **kw)

    def test_a_judged_round_with_its_log_is_resumed(self):
        self.assertEqual(self.plan(), {"session": SID, "kind": "codex", "log": self.codex_log, "round": 1, "head": "a" * 40,
                                       "findings": FIRST, "verdict": "must_fix"})

    def test_a_claude_code_reviewer_is_resumed_by_its_own_session_id(self):
        got = self.plan({**self.last, "log": self.claude_log}, agent="claude")
        self.assertEqual((got["kind"], got["session"]), ("claude", CLAUDE_SID))

    def test_round_1_the_final_check_and_a_design_round_say_nothing(self):
        self.assertIsNone(self.plan(last={}))
        self.assertIsNone(self.plan(final=True))
        self.assertIsNone(self.plan(design=True))

    def test_off_says_nothing(self):
        with mock.patch.object(review_continue, "on", lambda s, t: False):
            self.assertIsNone(self.plan())

    def test_fresh_and_why(self):
        for last, why in (
                ({"round": 1, "head": "a" * 40}, "was recorded without a reviewer's log"),
                ({"round": 1, "head": "a" * 40, "log": os.path.join(self.dir, "gone", f"rollout-x-{SID}.jsonl")}, "no longer on this machine"),
                ({"round": 1, "head": "a" * 40, "log": os.path.join(self.dir, "notes.jsonl")}, "no session id Herdr can read"),
                ({**self.last, "log": self.claude_log}, "was Claude Code's, not Codex's")):
            got = self.plan(last)
            self.assertEqual(list(got), ["fresh"])
            self.assertIn(why, got["fresh"])

    def test_a_dispute_on_the_same_commit_is_judged_by_a_fresh_reviewer(self):
        again = review_continue.plan(self.s, self.t, self.last, "a" * 40, "codex", alive=lambda x: False)
        self.assertIn("same commit", again["fresh"])
        self.assertIn("same commit", self.plan(note="the worker disputes it")["fresh"])

    def test_an_answer_too_long_to_hand_over_in_a_resumed_session_starts_fresh(self):
        self.assertIn("too long", self.plan(answer="x" * 20001)["fresh"])
        self.assertEqual(self.plan(answer="x" * 20000)["session"], SID)

    def test_unconfirmed_settings_start_fresh_and_say_so(self):
        with mock.patch.object(review_continue, "on", lambda s, t: None):
            self.assertIn("couldn't read the settings", self.plan()["fresh"])

    def test_a_session_that_ended_on_its_providers_stop_is_not_resumed(self):
        stop = {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t9", "last_agent_message": None,
                                                   "error": {"message": "You've hit your usage limit. Try again at 3:00 PM.",
                                                             "codex_error_info": "usage_limit_exceeded"}}}
        with open(self.codex_log, "w") as f:
            for r in T.codex_rows("Review rv-1 of x.", FIRST) + [{"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t9"}}, stop]:
                f.write(json.dumps(r) + "\n")
        self.assertIn("provider's stop", self.plan()["fresh"])

    def test_a_session_its_cli_wouldnt_resume_is_never_chosen_again(self):
        self.t["review_unresumable"] = [SID]
        self.assertIn("wouldn't resume", self.plan()["fresh"])

    def test_a_reviewer_whose_terminal_is_still_open_is_not_resumed(self):
        got = self.plan(alive=lambda launch: launch == "rv-1")
        self.assertIn("terminal is still open", got["fresh"])

    def test_each_of_several_reviewers_continues_its_own(self):
        last = {"round": 1, "head": "a" * 40, "verdict": "must_fix", "slots": [
            {"agent": "claude", "outcome": "passed", "verdict": "clear", "findings": "Fine.", "log": self.claude_log, "launch": "rv-c"},
            {"agent": "codex", "outcome": "must_fix", "verdict": "must_fix", "findings": FIRST, "log": self.codex_log, "launch": "rv-x"}]}
        self.assertEqual((self.plan(last, "codex")["session"], self.plan(last, "codex")["findings"]), (SID, FIRST))
        self.assertEqual((self.plan(last, "claude")["session"], self.plan(last, "claude")["findings"]), (CLAUDE_SID, "Fine."))

    def test_a_reviewer_that_judged_nothing_last_round_starts_fresh(self):
        last = {"round": 1, "head": "a" * 40, "slots": [{"agent": "claude", "outcome": "passed", "findings": "x", "log": self.claude_log}]}
        self.assertIn("gave no judged findings", self.plan(last, "codex")["fresh"])

    def test_the_arguments_that_resume(self):
        self.assertEqual(review_continue.resume_args("codex", SID), ["resume", SID])
        self.assertEqual(review_continue.resume_args("claude", CLAUDE_SID), [f"--resume={CLAUDE_SID}"], "one word: never takes the prompt")


class TheWordsTheRecordSays(unittest.TestCase):
    def test_continued_and_fresh(self):
        c = {"continued": {"from_round": 1, "session": SID, "kind": "codex", "head": "a" * 12}}
        self.assertEqual(review_continue.words(c), "continued round 1's reviewer (session 33333333)")
        self.assertEqual(review_continue.words({"fresh_why": "its last session's log is no longer on this machine"}),
                         "started a fresh reviewer: its last session's log is no longer on this machine")

    def test_nothing_when_the_switch_had_nothing_to_say(self):
        self.assertEqual(review_continue.words({"round": 1}), "")

    def test_one_clause_per_reviewer(self):
        rec = {"slots": [{"agent": "codex", "continued": {"from_round": 1, "session": SID}},
                         {"agent": "claude", "fresh_why": "another kind"}]}
        self.assertEqual(review_continue.words(rec), "Codex: continued round 1's reviewer (session 33333333); "
                         "Claude Code: started a fresh reviewer: another kind")

    def test_a_launch_row_keeps_only_what_the_record_needs(self):
        self.assertEqual(review_continue.row_note({"fresh": "why"}), {"fresh_why": "why"})
        self.assertEqual(review_continue.row_note({"session": SID, "kind": "codex", "round": 1, "head": "a" * 40, "log": "/x"}),
                         {"continued": {"from_round": 1, "head": "a" * 12, "session": SID, "kind": "codex", "log": "/x"}})
        self.assertEqual(review_continue.row_note(None), {})


class TheResumedTurnIsTheAnswer(unittest.TestCase):
    """review_log.first_answer(…, resumed): a continued reviewer's log holds every earlier round's turn too."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(T.shutil.rmtree, self.dir, True)
        self.p1, self.p2 = 'Review rv-aaaaaaaaaaaa of "Fix" at commit abc.', 'Review rv-bbbbbbbbbbbb of "Fix" at commit def.'

    def log(self, second_answer=SECOND, second_end="complete"):
        rows = T.codex_rows(self.p1, FIRST)
        turn2 = T.codex_rows(self.p2, second_answer, second_end)[3:]   # not its session_meta, task_started or AGENTS.md item again
        return T.write(os.path.join(self.dir, "log.jsonl"), rows + turn2)

    def test_the_turn_that_names_the_launch_is_the_answer(self):
        self.assertEqual(review_log.first_answer(self.log(), "rv-bbbbbbbbbbbb", resumed=True), (SECOND, None))

    def test_without_resumed_a_log_that_starts_on_another_launch_is_not_this_ones(self):
        self.assertEqual(review_log.first_answer(self.log(), "rv-bbbbbbbbbbbb"), (None, "not this launch"))

    def test_the_resumed_turn_not_ended_yet_has_no_answer(self):
        self.assertEqual(review_log.first_answer(self.log("half", None), "rv-bbbbbbbbbbbb", resumed=True), (None, "no answer yet"))

    def test_a_launch_the_log_never_got_is_not_this_ones(self):
        self.assertEqual(review_log.first_answer(self.log(), "rv-cccccccccccc", resumed=True), (None, "not this launch"))


class RoundTwoOnTheTasksOwnRepo(unittest.TestCase):
    """`reviewed` twice on a throwaway task: what the second round starts and what its record says."""

    git, commit, reviewed, answer = (T.ReviewedStartsAndRecords.git, T.ReviewedStartsAndRecords.commit,
                                     T.ReviewedStartsAndRecords.reviewed, T.ReviewedStartsAndRecords.answer)

    def setUp(self):   # noqa: F811
        T.ReviewedStartsAndRecords.setUp(self)
        self.file = os.path.join(self.root, "settings.json")
        self.settings({})
        p = mock.patch.object(settings_mod, "SETTINGS", self.file)
        p.start()
        self.addCleanup(p.stop)

    def settings(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)

    def round_one(self):
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], FIRST)
        self.reviewed()
        return a

    def round_two(self, **more):
        a = self.round_one()
        self.commit("the fix")
        self.reviewed(**more)
        return a, self.hc.calls[-1], self.task["review_launches"][-1]

    def resumed_answer(self, row, words):
        """Its resumed reviewer's turn ended: the turn is appended to the session's own log, as Codex and Claude Code do."""
        with open(row["prompt"]) as f:
            prompt = f.read()
        turn = T.codex_rows(prompt, words)[3:]
        with open(row["log"], "a") as f:
            for r in turn:
                f.write(json.dumps(r) + "\n")
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})

    def test_round_1_is_a_fresh_reviewer(self):
        self.commit("fixed")
        self.reviewed()
        argv = self.hc.calls[-1]
        self.assertNotIn("resume", argv)
        [row] = self.task["review_launches"]
        self.assertNotIn("continued", row)
        self.assertNotIn("fresh_why", row)
        self.assertIn("with fresh eyes", argv[-1])

    def test_round_2_resumes_round_1s_session_by_default(self):
        a, call, row = self.round_two()
        self.assertEqual(call[-3:-1], ["resume", SID], "the reviewer's own flags, then resume <session id>, then the prompt")
        self.assertEqual(call[call.index("--") + 1:][2:6], ["codex", "--no-daemon", "-c", 'x={":root"="read"}'])
        self.assertEqual(row["continued"], {"from_round": 1, "head": a[:12], "session": SID, "kind": "codex",
                                            "log": self.task["reviews"][0]["log"]})
        self.assertNotIn("fresh_why", row)

    def test_what_a_continued_reviewer_is_handed(self):
        a, call, row = self.round_two()
        prompt = call[-1]
        self.assertTrue(prompt.startswith(f'Review {row["id"]} of "Fix the login" at commit '), prompt[:80])
        self.assertIn("You continue your review of this task's change, read-only: round 2 of 2", prompt)
        self.assertIn("You are the same reviewer that gave round 1", prompt)
        self.assertIn(f"Your own findings in round 1, on commit {a[:12]}, verdict: must fix:\n{FIRST}", prompt)
        self.assertIn("for each finding of yours above say whether it is fixed now", prompt)
        self.assertIn(f"The last recorded round, round 1, was on {a[:12]}", prompt, "the change since, as a fresh later round has it")
        self.assertIn("Must fix: major and up", prompt)
        self.assertIn("the word Verdict and a colon", prompt, "its findings contract is the same")
        self.assertNotIn("with fresh eyes", prompt)
        self.assertNotIn("reviewer.md", prompt, "its instructions are already in its context")
        self.assertNotIn("Make it say fixed.", prompt.split("Your own findings")[1], "not the whole fresh prompt's earlier rounds again")

    def test_its_workers_answer_to_its_findings_is_handed_too(self):
        _, call, _ = self.round_two(answer="Retry now waits.")
        self.assertIn("Your worker's own words on them (what it changed, or why not):\nRetry now waits.", call[-1])

    def test_the_record_and_show_say_which_round_continued(self):
        a, call, row = self.round_two()
        self.resumed_answer(row, SECOND)
        self.reviewed()
        [r1, r2] = self.task["reviews"]
        self.assertNotIn("continued", r1)
        self.assertNotIn("continued_words", r1, "round 1 is always fresh and says nothing")
        self.assertEqual(r2["continued"], {"from_round": 1, "head": a[:12], "session": SID, "kind": "codex", "log": r1["log"]})
        self.assertEqual(r2["continued_words"], "continued round 1's reviewer (session 33333333)")
        self.assertEqual(r2["text"], SECOND, "the answer is the resumed turn's, not round 1's")
        self.assertEqual(r2["verdict"], "clear")

    def test_a_repo_with_its_own_review_rounds_still_continues(self):
        # the person: "all projects, just make sure we enable it everywhere"
        main = self.store.loc["folder"]
        self.settings({"repos": {main: {"tasks": {"review_rounds": 2, "must_fix": "blocker"}}}})
        _, call, row = self.round_two()
        self.assertEqual(call[-3:-1], ["resume", SID])
        self.assertIn("continued", row)

    def test_off_everywhere_every_round_is_fresh_and_says_nothing(self):
        self.settings({"everywhere": {"tasks": {"review_continue": False}}})
        _, call, row = self.round_two()
        self.assertNotIn("resume", call)
        self.assertIn("with fresh eyes", call[-1])
        self.assertNotIn("continued", row)
        self.assertNotIn("fresh_why", row)

    def test_off_in_the_repo_alone(self):
        main = self.store.loc["folder"]
        self.settings({"repos": {main: {"tasks": {"review_continue": False}}}})
        _, call, _ = self.round_two()
        self.assertNotIn("resume", call)

    def test_a_session_whose_log_is_gone_starts_fresh_and_the_record_says_why(self):
        self.round_one()
        os.remove(self.task["reviews"][-1]["log"])
        self.commit("the fix")
        self.reviewed()
        call, row = self.hc.calls[-1], self.task["review_launches"][-1]
        self.assertNotIn("resume", call)
        self.assertIn("with fresh eyes", call[-1])
        self.assertEqual(row["fresh_why"], "its last session's log is no longer on this machine")
        self.answer(row, SECOND)
        self.reviewed()
        self.assertEqual(self.task["reviews"][-1]["continued_words"],
                         "started a fresh reviewer: its last session's log is no longer on this machine")

    def test_a_reviewer_stopped_by_a_limit_after_its_verdict_is_not_resumed(self):
        self.round_one()
        stop = [{"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t9"}},
                {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t9", "last_agent_message": None,
                                                  "error": {"message": "You've hit your usage limit. Try again at 3:00 PM.",
                                                            "codex_error_info": "usage_limit_exceeded"}}}]
        with open(self.task["reviews"][-1]["log"], "a") as f:
            for r in stop:
                f.write(json.dumps(r) + "\n")
        self.commit("the fix")
        self.reviewed()
        call, row = self.hc.calls[-1], self.task["review_launches"][-1]
        self.assertNotIn("resume", call)
        self.assertEqual(row["fresh_why"], "its last reviewer's session ended on its provider's stop, so it isn't resumed")

    def test_a_cli_that_wont_resume_fails_the_launch_and_the_next_one_is_fresh_with_its_why(self):
        _, call, row = self.round_two()
        self.hc.terms[row["address"]].update(state="finished", turn=0, status={"state": "idle"})   # exited, no new turn
        v, text = self.reviewed()
        self.assertIn("its CLI wouldn't resume the last round's session", text)
        self.assertIn("as a fresh reviewer, and its record says why", text)
        self.assertEqual((row["state"], row["why"], row.get("resume_failed")), ("failed", "not this launch", True))
        self.assertEqual(self.task["review_unresumable"], [SID])
        self.assertEqual(len(self.task.get("reviews") or []), 1, "no round used")
        self.reviewed()
        call, again = self.hc.calls[-1], self.task["review_launches"][-1]
        self.assertNotIn("resume", call)
        self.assertEqual(again["fresh_why"], "the reviewer's CLI wouldn't resume its last session")
        self.assertIn("with fresh eyes", call[-1])

    def test_a_start_adopted_after_a_crash_keeps_its_continuation(self):
        # the slot saved "starting" with its continuation before `hc run`; a crash left no launch row: adopting reads the resumed turn
        a, call, row = self.round_two()
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})
        self.resumed_answer(row, SECOND)
        sl = {"slot": 1, "agent": "codex", "launch": row["id"], "name": row["name"], "at": row["at"], "command": row["command"],
              "continued": row["continued"]}
        rnd = {"id": "rd-1", "sha": row["sha"], "round": 2, "slots": [sl]}
        with mock.patch.object(review_slots, "hc_json", lambda *a: {"terminals": []}):
            adopted = review_slots.pending(app(self.store.loc["folder"]), self.task, rnd, sl)
        self.assertEqual(adopted["continued"], row["continued"])
        self.assertEqual(adopted["log"], row["continued"]["log"])
        self.assertEqual(review_log.first_answer(adopted["log"], row["id"], resumed=True), (SECOND, None))

    def test_the_final_check_is_always_fresh(self):
        a, _, _ = self.round_two()
        s = app(self.store.loc["folder"])
        self.assertIsNone(review_continue.plan(s, self.task, self.task["reviews"][-1], a, "codex", final=True))


if __name__ == "__main__":
    unittest.main()
