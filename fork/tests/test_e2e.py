"""The e2e run's pure parts (fork/e2e, dmalis/shepherdr#730): the judges, setup picking, trust-prompt reading, question
fingerprints, waits on the person and the hand-in's unproven lines. The run itself needs a throwaway service, real
agents and the private scratch repo, so it runs by hand (fork/e2e/README.md), never in the check."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)

import tempfile  # noqa: E402
import unittest  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "fork", "e2e"))
import observe  # noqa: E402
import report  # noqa: E402
import setups  # noqa: E402
import wrappers  # noqa: E402


def seen(name, **kw):
    o = observe.Observed(setups.BY_NAME[name])
    for k, v in kw.items():
        setattr(o, k, v)
    return o


class Judges(unittest.TestCase):
    def test_hands_off_lands_with_no_person_action(self):
        self.assertTrue(setups.judge_hands_off(seen("hands-off", task="E-1", merged_at=60))[0])
        ok, why = setups.judge_hands_off(seen("hands-off", task="E-1", merged_at=60,
                                              person_actions=[{"what": "Accept"}]))
        self.assertFalse(ok)
        self.assertIn("Accept", why)
        self.assertFalse(setups.judge_hands_off(seen("hands-off", task="E-1"))[0])

    def test_careful_needs_a_review_a_wait_and_the_accept(self):
        good = dict(task="E-1", reviewed=True, waited_for_person=True, accepted=True, merged_at=90)
        self.assertTrue(setups.judge_careful(seen("careful", **good))[0])
        for k in ("reviewed", "waited_for_person", "accepted", "merged_at"):
            self.assertFalse(setups.judge_careful(seen("careful", **{**good, k: None}))[0], k)

    def test_mvp_starts_at_once_lands_and_names_the_unproven(self):
        good = dict(task="E-1", merged_at=60, unproven=["Not reviewed"])
        self.assertTrue(setups.judge_mvp(seen("mvp", **good))[0])
        self.assertFalse(setups.judge_mvp(seen("mvp", **good, reviewed=True))[0])
        self.assertFalse(setups.judge_mvp(seen("mvp", **{**good, "unproven": []}))[0])
        asked = [{"text": "Which file?", "before_task": True}]
        self.assertIn("asked before", setups.judge_mvp(seen("mvp", **good, questions=asked))[1])
        held = seen("mvp", task="E-1", waited_for_person=True, wait_reason="Without review: waits for your Accept")
        self.assertIn("Without review", setups.judge_mvp(held)[1])

    def test_ask_first_holds_and_says_why(self):
        ok = seen("ask-first", task="E-1", waited_for_person=True, wait_reason="Ask me first: division")
        self.assertTrue(setups.judge_ask_first(ok)[0])
        vague = seen("ask-first", task="E-1", waited_for_person=True, wait_reason="Waits for your Accept")
        self.assertFalse(setups.judge_ask_first(vague)[0])
        self.assertFalse(setups.judge_ask_first(seen("ask-first", task="E-1", merged_at=50))[0])

    def test_two_reviewers_never_pass_the_missing_one(self):
        slots = [{"agent": "claude", "outcome": "passed"}, {"agent": "codex", "outcome": "missing"}]
        self.assertTrue(setups.judge_two_reviewers(seen("two-reviewers", task="E-1", slots=slots, ended_visibly=True))[0])
        passed = [{"agent": "codex", "outcome": "passed"}]
        self.assertFalse(setups.judge_two_reviewers(seen("two-reviewers", task="E-1", slots=passed, merged_at=9))[0])
        self.assertFalse(setups.judge_two_reviewers(seen("two-reviewers", task="E-1", slots=slots[:1], merged_at=9))[0])
        self.assertFalse(setups.judge_two_reviewers(seen("two-reviewers", task="E-1", slots=slots, stuck="x"))[0])
        self.assertIn("never started", setups.judge_two_reviewers(seen("two-reviewers", task="E-1", last_state="todo"))[1])

    def test_main_breaks_not_run_is_neither_pass_nor_fail(self):
        self.assertIsNone(setups.judge_main_breaks(seen("main-breaks", not_run="slice 3a isn't built"))[0])
        self.assertTrue(setups.judge_main_breaks(seen("main-breaks", task="E-1", held_for_red=True, merged_at=9))[0])
        self.assertFalse(setups.judge_main_breaks(seen("main-breaks", task="E-1", merged_on_red=True, merged_at=9))[0])


class Setups(unittest.TestCase):
    def test_six_in_order_and_by_name(self):
        self.assertEqual([s["name"] for s in setups.pick(["all"])],
                         ["hands-off", "careful", "mvp", "ask-first", "two-reviewers", "main-breaks"])
        self.assertEqual([s["name"] for s in setups.pick(["mvp", "careful"])], ["careful", "mvp"])
        with self.assertRaises(SystemExit):
            setups.pick(["nope"])

    def test_switches_lay_the_setup_over_the_base(self):
        sw = setups.switches(setups.BY_NAME["mvp"])
        self.assertEqual(sw["review_rounds"], 0)
        self.assertEqual(sw["must_fix"], "blocker")
        self.assertEqual(setups.switches(setups.BY_NAME["ask-first"])["ask_first_for"], ["division"])


class Reading(unittest.TestCase):
    def test_claude_trust_prompt(self):
        s = "Do you trust the files in this folder?\n❯ 1. Yes, I trust this folder\n  2. No, exit\n"
        self.assertEqual(observe.trust_prompt(s), ["enter"])
        s2 = "  1. Yes, I trust this folder\n❯ 2. No, exit\n"
        self.assertEqual(observe.trust_prompt(s2), ["down", "enter"])
        self.assertIsNone(observe.trust_prompt("Do you want to run this command?\n❯ 1. Yes\n  2. No"))

    def test_codex_trust_screen(self):
        s = "  Trust this folder? Codex can read, edit, and run files here.\n› 1. Trust and continue\n  2. Back\n"
        self.assertEqual(observe.trust_prompt(s), ["enter"])

    def test_cards_answer_by_index_and_never_hand_a_trust_screen_to_an_agent(self):
        self.assertEqual(observe.card_answer("Merge it?", ["No", "Yes (Recommended)"]), {"choice": 1})
        self.assertEqual(observe.card_answer("Which file?", ["a.py", "b.py"]), {"choice": 0})
        how = observe.card_answer('The reviewer is waiting on its "Trust this folder?" screen.', ["Trust it (Recommended)"])
        self.assertIn("other", how)

    def test_a_blocked_screen_says_its_question_not_its_banner(self):
        s = "▐▛███▜▌ Claude Code\n Sonnet\n❯ Please add\n─────\n ☐ Codex trust\n│ Let Codex trust it?\n❯ 1. Trust it\n  2. No\n"
        self.assertTrue(observe.blocked_head(s).startswith("☐ Codex trust Let Codex trust it?"))

    def test_an_agents_own_menu_blocks_it_even_when_hc_says_done(self):
        menu = ("● I added the task.\n  Teach auto mode about your environment?\n  ❯ Also scan shell history     on\n"
                "    Continue\n  ↑/↓ to navigate · Space to toggle · Esc to cancel\n")
        self.assertTrue(observe.menu_open(menu))
        self.assertFalse(observe.menu_open("● Done.\n╭────╮\n│ > │\n╰────╯\n  ? for shortcuts\n"))

    def test_fingerprint_matches_the_same_question_asked_again(self):
        self.assertEqual(observe.fingerprint("Merge it on its own? (1)"), observe.fingerprint("merge it on its own?"))
        self.assertNotEqual(observe.fingerprint("Merge it?"), observe.fingerprint("Review it?"))

    def test_waits_on_the_person(self):
        self.assertTrue(observe.waits_on_person({"state": "ready", "status_text": "Waits for your Accept"})[0])
        self.assertFalse(observe.waits_on_person({"state": "running", "status_text": "Working"})[0])
        self.assertTrue(observe.waits_on_person({"state": "ready", "needs": "accept"})[0])
        held = observe.waits_on_person({"state": "ready", "status_text": "Ready",
                                        "waits_why": "Ask me first: a reviewer named division."})
        self.assertEqual(held, (True, "Ready · Ask me first: a reviewer named division."))
        self.assertFalse(observe.waits_on_person({"state": "running", "status_text": "Working", "waits_why": "x"})[0])
        self.assertTrue(observe.WAITS_ON_GITHUB.search("Waiting for GitHub"))
        self.assertFalse(observe.WAITS_ON_GITHUB.search("Ready"))

    def test_unproven_lines_from_any_shape(self):
        ev = {"evidence": {"unproven": ["The phone layout"], "lines": ["Tests pass", "Not reviewed: review was off"]}}
        got = observe.unproven_lines(ev)
        self.assertIn("The phone layout", got)
        self.assertIn("Not reviewed: review was off", got)
        self.assertNotIn("Tests pass", got)

    def test_changes_for_the_timeline(self):
        self.assertEqual(observe.changes(None, {"ref": "E-1", "state": "queued"}), ["task E-1 added (queued)"])
        self.assertEqual(observe.changes({"state": "running"}, {"state": "ready", "merged": True}),
                         ["state: ready", "merged"])


class Output(unittest.TestCase):
    def test_the_report_writes_every_setup(self):
        o = seen("mvp", task="E-1", merged_at=60, unproven=["Not reviewed"])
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
        self.assertIn("a &lt;b&gt; problem", html)
        self.assertIn("Feedback abc", html)
        self.assertIn("| mvp | PASS |", md)
        self.assertIn("| main-breaks | not run |", md)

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

    def test_the_missing_codex_is_signed_out_and_goes_away(self):
        with tempfile.TemporaryDirectory() as d:
            wrappers.codex_missing(d, True)
            import subprocess
            r = subprocess.run([os.path.join(d, "codex"), "login", "status"], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (1, "Not logged in"))
            wrappers.codex_missing(d, False)
            self.assertFalse(os.path.exists(os.path.join(d, "codex")))


if __name__ == "__main__":
    unittest.main()
