"""Who may set a task's Review, rounds and proof (core rebuild layer 10, part 10b part 2; dmalis/shepherdr#920, #834;
docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10b, part 2").

One rule, authority.may_set, on caller(): the developer always; staff and another project's Assistant ask the developer
on the task's card; the task's own Assistant sets Review, Review rounds, Final check and Proof itself, listed as its
own, when Who decides in its folder's settings is the Assistant, it hasn't said ready, the same edit moves it nowhere,
no review hold of the developer's is open, and no round is added once review is used up. Whatever Merge says: under a
Merge that lands on its own it is still the Assistant's, said plainly (the developer's decision on #920). Behind the
layer's switch, `settlement`, off: off, every path is as before (test_settings_are_law pins it).

A real task list on disk and a throwaway settings file, through test_answer_first's fakes (only hc is faked); who
calls is caller.caller()'s answer, faked here (test_caller proves caller() itself)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import test_answer_first  # noqa: E402  (its class reused below, never imported by name: its tests would run here too)

OWN, OTHER, WORKER, DEVELOPER = "assistant:sp1", "assistant:sp2", "worker:sticker#1", "developer"


class TheRule(unittest.TestCase):
    """authority.may_set, from data only: each condition alone turns the Assistant's own setting into a card."""

    def test_the_table(self):
        from shepherdr_task.authority import may_set
        ok = {"decides": "assistant"}
        rows = [
            (["review"], DEVELOPER, {"decides": "person", "ready": True}, ("developer", None)),
            (["review"], OWN, ok, ("assistant", None)),
            (["review", "review_rounds", "final_check", "proof"], OWN, ok, ("assistant", None)),
            (["review"], "assistant:vm/sp1", ok, ("assistant", None)),       # a routed id: the project id counts
            (["review"], WORKER, ok, ("card", "staff")),
            (["review"], "reviewer:sticker#1", ok, ("card", "staff")),
            (["review"], "unplaced", ok, ("card", "staff")),
            (["review"], OTHER, ok, ("card", "other")),
            (["merge"], OWN, ok, ("card", "field")),
            (["review", "decides"], OWN, ok, ("card", "field")),
            (["review_not_green"], OWN, ok, ("card", "field")),
            (["review"], OWN, {"decides": "person"}, ("card", "decides")),
            (["review"], OWN, {**ok, "ready": True}, ("card", "ready")),
            (["review"], OWN, {**ok, "moves": True}, ("card", "moves")),
            (["review"], OWN, {**ok, "hold": True}, ("card", "hold")),
            (["review_rounds"], OWN, {**ok, "more_rounds": True}, ("allowance", "allowance")),
            (["review"], OWN, {**ok, "more_rounds": True}, ("assistant", None)),
        ]
        for fields, who, facts, want in rows:
            with self.subTest(fields=fields, who=who, facts=facts):
                self.assertEqual(may_set(fields, "sp1", who, facts), want)
        self.assertEqual(may_set(["review"], None, OWN, ok), ("card", "other"), "a task with no project: no Assistant's")


class AssistantSets(unittest.TestCase):
    _a = test_answer_first.AnAnswerReachesTheWorkerFirst
    run_cmd, add, task, edit, say, open_review_wait, answer = _a.run_cmd, _a.add, _a.task, _a.edit, _a.say, \
        _a.open_review_wait, _a.answer
    del _a

    def setUp(self):
        test_answer_first.AnAnswerReachesTheWorkerFirst.setUp(self)
        from shepherdr_task import caller, overrides, settings
        self.overrides, self.settings = overrides, settings
        self.who, self.terminal, self.used = OWN, True, 0   # used: the review rounds it ran (none yet)
        for p in (mock.patch.object(caller, "caller", lambda *a, **k: self.who),
                  mock.patch.object(self.commands, "rounds_used", lambda t: self.used),
                  mock.patch("shepherdr_task.feedback_page.in_agent_terminal", lambda: self.terminal)):
            p.start()
            self.addCleanup(p.stop)
        self.write_settings()
        # a task of project sp1 that hasn't used its review: no decision open
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["space"] = "sp1"
            for k in ("ask", "wait", "review_out"):
                t.pop(k, None)
            s.dirty = True

    def write_settings(self, decides="assistant", switch=True, merge=None, repos=None):
        tasks = {"decides": decides, **({"merge": merge} if merge else {})}
        d = {"everywhere": {"tasks": tasks, **({"plugins_on": ["settlement"]} if switch else {})},
             **({"repos": repos} if repos else {})}
        with open(self.settings.SETTINGS, "w") as f:
            json.dump(d, f)

    def stored(self, ref=None, folder=None):
        with self.store_mod.Store(self.store_mod.locate(folder or self.folder), write=False) as s:
            return json.loads(json.dumps(s.find(ref or self.ref)))

    def edit_cmd(self, **kw):
        base = dict(title=None, prompt=None, prompt_file=None, set=None, why=None, json=False)
        return self.run_text(self.commands.cmd_edit, **{"id": self.ref, **base, **kw})

    def run_text(self, fn, **kw):
        import argparse
        import contextlib
        import io
        base = dict(folder=self.folder, json=False, id=None, title=None, prompt=None, prompt_file=None, here=False,
                    worktree=False, after=None, space=None, at=None, in_=None, agent=None, model=None, effort=None,
                    argv=None, parent=None, now=False, base=None, start_notes=None, finish_notes=None, set=None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fn(argparse.Namespace(**{**base, **kw}))
        return out.getvalue()

    def asked(self, **kw):
        from shepherdr_task.overrides import Asked
        with self.assertRaises(Asked) as e:
            self.edit_cmd(**kw)
        return str(e.exception)

    def settings_line(self, t, label):
        from shepherdr_task.settings import settings_block
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            block = settings_block(s, t)
        return next(x for x in block.split("\n") if x.startswith(f"- {label}:"))

    # ---- the task's own Assistant: no card, listed as its own --------------------------------------------------

    def test_review_off_at_add_raises_no_card_and_shows_who_chose_it(self):
        said = self.run_text(self.commands.cmd_add, title="Release notes", here=True, space="sp1", set=["review=off"])
        self.assertIn("Set by the Assistant (listed on its Start card and hand-in): Review off.", said)
        ref = said.split("for commands only: ")[1].split(")")[0]
        t = self.stored(ref)
        self.assertFalse(t.get("override_asks"), "no card for the developer")
        self.assertEqual(t["set"]["review"], "off")
        self.assertEqual({k: t["overrides"]["review"][k] for k in ("by", "how")}, {"by": "assistant", "how": "own"})
        self.assertTrue(self.settings_line(t, "Review").endswith("(set by the Assistant)"))

    def test_rounds_later_too_with_no_card(self):
        said = self.edit_cmd(set=["review.rounds=3"])
        self.assertIn("Set by the Assistant: Review rounds 3.", said)
        t = self.stored()
        self.assertEqual((t["set"]["review_rounds"], t["overrides"]["review_rounds"]["by"]), (3, "assistant"))
        self.assertFalse(t.get("override_asks"))

    def test_proof_too_and_a_workers_proof_is_asked(self):
        self.edit_cmd(set=["proof=on"])
        t = self.stored()
        self.assertEqual((t["set"]["proof"], t["overrides"]["proof"]["how"]), ("on", "own"))
        self.assertTrue(self.settings_line(t, "Proof").endswith("(set by the Assistant)"))
        self.who = WORKER
        self.asked(set=["proof=off"])
        t = self.stored()
        self.assertEqual(t["set"]["proof"], "on")
        self.assertEqual([(r["field"], r["by"]) for r in t["override_asks"]], [("proof", "its worker")])

    def test_under_a_merge_that_lands_by_itself_it_is_still_the_assistants_said_plainly(self):
        """The developer's decision on #920 drops the proposal's third condition: under a Merge that lands on its
        own the Assistant's choice stands, and every place says so plainly."""
        for merge in ("checks", "auto"):
            with self.subTest(merge):
                self.write_settings(merge=merge)
                said = self.edit_cmd(set=["review=off"])
                self.assertIn("Set by the Assistant: Review off.", said)
                t = self.stored()
                self.assertFalse(t.get("override_asks"))
                self.assertTrue(self.settings_line(t, "Review").endswith("(set by the Assistant)"))
                self.edit_cmd(set=["review=on"])

    def test_review_back_to_settings_at_add(self):
        said = self.run_text(self.commands.cmd_add, title="Deploy", here=True, space="sp1", set=["review=default"])
        ref = said.split("for commands only: ")[1].split(")")[0]
        t = self.stored(ref)
        self.assertNotIn("review", t.get("set") or {})
        self.assertFalse(t.get("override_asks") or (t.get("overrides") or {}).get("review"))

    def test_answer_final_check_by_its_own_assistant(self):
        self.edit(brief_review={"on": True}, review_records=True, mode="worktree")   # a task on Final check's path
        self.used = 1
        self.open_review_wait()
        self.answer("Ship it: the last fix is a typo", final_check="off")
        t = self.stored()
        self.assertEqual((t["set"]["final_check"], t["overrides"]["final_check"]["by"]), ("off", "assistant"))

    def test_a_schedules_set_by_its_own_assistant(self):
        a = {"title": "Nightly notes", "space": "sp1"}
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.overrides.schedule_sets(a, ["review=off"], s)
            self.assertEqual(a["set_by"]["review"]["by"], "assistant")
            self.who = OTHER
            with self.assertRaises(self.Fail):
                self.overrides.schedule_sets({"title": "Theirs", "space": "sp1"}, ["review=off"], s)

    # ---- the developer's, or a card, as before -------------------------------------------------------------------

    def test_who_decides_you_keeps_it_the_developers(self):
        self.write_settings(decides="person")
        msg = self.asked(set=["review=off"])
        self.assertIn("Who decides is the developer", msg)
        t = self.stored()
        self.assertNotIn("review", t.get("set") or {})
        self.assertEqual([(r["field"], r["by"]) for r in t["override_asks"]], [("review", "the Assistant")])

    def test_a_worker_still_asks_and_merge_stays_the_developers(self):
        self.who = WORKER
        self.asked(set=["review=off"])
        self.who = OWN
        self.asked(set=["merge=auto"])
        self.asked(set=["review=off", "merge=auto"])   # mixed: the whole edit asks, nothing moves
        t = self.stored()
        self.assertFalse({"review", "merge"} & set(t.get("set") or {}))

    def test_another_spaces_assistant_still_asks(self):
        self.who = OTHER
        msg = self.asked(set=["review=off"])
        self.assertIn("only the task's own project's Assistant", msg)

    def test_a_move_to_another_space_in_the_same_edit_still_asks(self):
        self.asked(set=["review=off"], space="sp2")
        t = self.stored()
        self.assertEqual(t["space"], "sp1", "nothing in the edit moved")
        self.assertNotIn("review", t.get("set") or {})

    def test_a_move_to_another_folder_in_the_same_edit_still_asks(self):
        other = self.other_folder()
        self.asked(set=["review=off"], move_to=other)
        self.assertEqual(self.stored()["title"], "Sticker book", "still here: nothing moved")

    def test_rounds_once_review_is_used_up_go_through_its_allowance(self):
        self.used = 1
        self.open_review_wait()
        with self.assertRaises(self.Fail) as e:
            self.edit_cmd(set=["review.rounds=5"])
        self.assertIn("through review-more", str(e.exception))
        t = self.stored()
        self.assertNotIn("review_rounds", t.get("set") or {})
        self.assertFalse(t.get("override_asks"))

    def test_after_ready_it_is_the_developers_card_again(self):
        self.edit(state="ready", ready_at=1)
        self.assertIn("it already said ready", self.asked(set=["review=off"]))

    def test_a_hold_ask_me_gave_the_developer_is_never_cleared(self):
        from shepherdr_task import wait_record
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["ask"] = {"id": "e" * 16, "q": "Review is used up", "at": 1, "by": "herdr", "review": "none",
                        "person": True}
            wait_record.open_typed(t, t["ask"])
            s.dirty = True
        self.assertIn("waits for the developer", self.asked(set=["review=off"]))
        self.assertTrue(self.stored()["ask"]["person"])

    def test_the_developer_always(self):
        self.who, self.terminal = DEVELOPER, False
        self.write_settings(decides="person")
        self.edit(state="ready", ready_at=1)
        self.edit_cmd(set=["review=off", "proof=on"])
        t = self.stored()
        self.assertEqual({f: t["overrides"][f]["by"] for f in ("review", "proof")}, {"review": "person", "proof": "person"})

    def test_switch_off_approvals_auto_is_the_same_rule(self):
        """#603: Approvals is the one rule, the settlement switch off too: Auto, the task's own Assistant sets Review
        and Review rounds with no card (the developer saw 20 such cards in a day); Ask me, the card as before."""
        self.write_settings(switch=False)               # Approvals Auto
        said = self.run_text(self.commands.cmd_add, title="Release notes", here=True, space="sp1", set=["review=off"])
        self.assertIn("Set by the Assistant (listed on its Start card and hand-in): Review off.", said)
        self.edit_cmd(set=["review=off"])
        self.edit_cmd(set=["review_rounds=2"])
        t = self.stored()
        self.assertEqual((t["set"]["review"], t["set"]["review_rounds"]), ("off", 2))
        self.assertEqual({f: t["overrides"][f]["by"] for f in ("review", "review_rounds")}, {"review": "assistant", "review_rounds": "assistant"})
        self.edit_cmd(set=["proof=on"])                 # layer 17: Proof goes through the same rule
        t = self.stored()
        self.assertEqual((t["set"]["proof"], t["overrides"]["proof"]["how"]), ("on", "own"))
        # Merge stays the developer's, and another project's Assistant or a worker still asks
        self.asked(set=["merge=auto"])
        self.who = OTHER
        self.asked(set=["review=on"])
        self.who = WORKER
        self.asked(set=["review=on"])

    def test_switch_off_ask_me_as_before(self):
        self.write_settings(decides="person", switch=False)
        self.asked(set=["review=off"])                  # the Assistant's own: a card, as on main
        self.asked(set=["review_rounds=2"])
        self.asked(set=["proof=on"])                    # layer 17: Proof too

    def test_proof_goes_through_the_one_rule_on_both_callers_switch_on_or_off(self):
        """Layer 17 (the gates hold on every path; #603): a worker's Proof change is a card for the developer, at add
        and at edit, the settlement switch on or off; never applied with no card and no record."""
        for switch in (True, False):
            with self.subTest(switch=switch):
                self.write_settings(switch=switch)
                self.who = WORKER
                said = self.run_text(self.commands.cmd_add, title="Labels", here=True, space="sp1", set=["proof=off"])
                self.assertIn("Proof", said)
                ref = said.split("for commands only: ")[1].split(")")[0]
                t = self.stored(ref)
                self.assertNotIn("proof", t.get("set") or {}, "not applied")
                self.assertEqual([r["field"] for r in t["override_asks"]], ["proof"])
                self.asked(set=["proof=on"])
                t = self.stored()
                self.assertNotIn("proof", t.get("set") or {}, "not applied")
                self.assertIn("proof", [r["field"] for r in t["override_asks"]])
                # the person, from their own shell: theirs, and recorded
                self.who, self.terminal = DEVELOPER, False
                self.edit_cmd(set=["proof=on"])
                t = self.stored()
                self.assertEqual((t["set"]["proof"], t["overrides"]["proof"]["by"]), ("on", "person"))
                self.edit_cmd(set=["proof="])
                self.terminal = True

    # ---- a move checks again; the hand-in lists it -----------------------------------------------------------------

    def other_folder(self):
        other = os.path.join(self.tmp, "site")
        if not os.path.isdir(other):
            os.makedirs(other)
            subprocess.run(["git", "init", "-q", "-b", "main", other], check=True)
            subprocess.run(["git", "-C", other, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
                            "--allow-empty", "-m", "base"], check=True)
        return other

    def test_a_move_checks_each_value_again_at_the_destination(self):
        other = self.other_folder()
        said = self.run_text(self.commands.cmd_add, title="Labels", here=True, space="sp1", set=["review=off", "proof=on"])
        ref = said.split("for commands only: ")[1].split(")")[0]
        self.write_settings(repos={other: {"tasks": {"decides": "person"}}})   # there, Who decides is the developer
        self.who, self.terminal = DEVELOPER, False
        said = self.run_text(self.commands.cmd_edit, id=ref, set=None, why=None, move_to=other)
        self.assertIn("Review is back to its settings here (Who decides is the developer", said)
        self.assertIn("Proof is back to its settings here", said)
        with self.store_mod.Store(self.store_mod.locate(other), write=False) as s:
            t = json.loads(json.dumps(s.data["tasks"][-1]))
        self.assertFalse({"review", "proof"} & set(t.get("set") or {}))
        note = self.overrides.with_assistant_note(t, "- Checked by its tests")
        self.assertIn("- Set by the Assistant: Review back to its settings after the move (was off", note)

    def test_its_assistants_choices_show_on_the_hand_in(self):
        self.edit_cmd(set=["review=off", "proof=off"])
        t = self.stored()
        note = self.overrides.with_assistant_note(t, "- Checked by its tests")
        self.assertEqual(note, "- Checked by its tests\n- Set by the Assistant: Review off; Proof off")
        self.assertEqual(self.overrides.with_assistant_note(t, note), note, "once, swapped on a second hand-in")
        self.assertIsNone(self.overrides.with_assistant_note({}, None))


    # ---- the review round's blockers, each as found ----------------------------------------------------------------

    def test_a_move_that_fails_later_still_checked_at_the_destination(self):
        """Found: the destination's list was saved with the Assistant's values before the edit failed, unchecked."""
        other = self.other_folder()
        said = self.run_text(self.commands.cmd_add, title="Labels", here=True, space="sp1", set=["review=off", "proof=off"])
        ref = said.split("for commands only: ")[1].split(")")[0]
        self.write_settings(repos={other: {"tasks": {"decides": "person"}}})
        self.who, self.terminal = DEVELOPER, False
        with self.assertRaises(self.Fail):
            self.run_text(self.commands.cmd_edit, id=ref, set=["proof=maybe"], why=None, move_to=other)
        with self.store_mod.Store(self.store_mod.locate(other), write=False) as s:
            t = json.loads(json.dumps(s.data["tasks"][-1]))
        self.assertFalse({"review", "proof"} & set(t.get("set") or {}), "back to the destination's settings")

    def test_a_tasks_own_who_decides_never_stands_for_its_folders(self):
        """Found: a task's own decides=assistant let its Assistant set Review where the folder keeps it the developer's."""
        self.write_settings(decides="person")
        self.edit(set={"decides": "assistant"}, overrides={"decides": {"by": "person", "how": "direct", "at": 1}})
        self.assertIn("Who decides is the developer", self.asked(set=["review=off"]))

    def test_a_schedules_run_keeps_its_assistants_values_as_its_assistants(self):
        """Found: a run wraps the Assistant's attribution under its schedule, so a move and the hand-in missed it."""
        other = self.other_folder()
        a = {"title": "Nightly notes", "space": "sp1", "set_by": {"review": {"by": "assistant", "how": "own", "at": 1}}}
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t.update(state="todo", set={"review": "off"})
            self.overrides.from_schedule(t, a)
            s.dirty = True
        t = self.stored()
        self.assertEqual(self.overrides.with_assistant_note(t, None), "- Set by the Assistant: Review off")
        self.write_settings(repos={other: {"tasks": {"decides": "person"}}})
        self.who, self.terminal = DEVELOPER, False
        said = self.run_text(self.commands.cmd_edit, id=self.ref, set=None, why=None, move_to=other)
        self.assertIn("Review is back to its settings here", said)

    def test_a_workers_own_details_line_is_never_taken(self):
        """Found: ready dropped a worker's own "- Set by the Assistant: …" line, the switch off too."""
        mine = "- Checked it\n- Set by the Assistant: deployment target"
        self.assertEqual(self.overrides.with_assistant_note({}, mine), mine, "nothing of its own: as written")
        t = {"set": {"review": "off"}, "overrides": {"review": {"by": "assistant", "how": "own"}}}
        got = self.overrides.with_assistant_note(t, mine)
        self.assertEqual(got, mine + "\n- Set by the Assistant: Review off")
        self.assertEqual(self.overrides.with_assistant_note(t, got), got, "its own line swapped, the worker's kept")
        t["set"], t["overrides"] = {}, {}
        self.assertEqual(self.overrides.with_assistant_note(t, got), mine, "only its own line goes")


if __name__ == "__main__":
    unittest.main()
