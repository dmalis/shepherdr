"""Messages are never cut silently (dmalis/shepherdr#598).

Words the Assistant or the person give a task reach its worker and stay on the task whole. Where a display must be
shorter, only the display is shortened, ending "(cut; all of it: shepherdr-task show <task>)"; where a limit stays,
the command refuses before anything is sent.

The answer paths run end to end on test_answer_first's harness (a real task list on disk, the real held list, a fake
worker that records what reaches it; its setUp and helpers reused as class attributes, never subclassed, so its own
tests don't run twice). The alert runs on test_hand_up's AlertCommand fakes. hc is never run."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import test_answer_first  # noqa: E402  (its class reused below, never imported by name: it would run here too)
import test_hand_up  # noqa: E402
import test_review_records  # noqa: E402

from shepherdr_task import alert_words, hand_up, landing, review_decide, review_without, wait_record  # noqa: E402
# imported before any test patches feedback.problems: feedback_ship binds it at import, and would keep the fake
from shepherdr_task import feedback, feedback_post, feedback_ship  # noqa: E402,F401
from shepherdr_task.base import Fail  # noqa: E402

# 1,500 characters of plain words, one space apart (what " ".join(x.split()) keeps as it is)
LONG = " ".join(f"w{i:04d}" for i in range(250)) + "."
assert len(LONG) == 1500
WAIT = test_answer_first.WAIT


class WordsReachTheWorkerWhole(unittest.TestCase):
    """`answer --land fix|follow-up|hold`, a typed answer and `reply`: the worker's message and `show --json` have
    every word."""
    _a = test_answer_first.AnAnswerReachesTheWorkerFirst
    run_cmd, add, task, edit, open_review_wait, say, answer = _a.run_cmd, _a.add, _a.task, _a.edit, _a.open_review_wait, _a.say, _a.answer

    def setUp(self, _setup=_a.setUp):
        _setup(self)
    del _a

    def landing_wait(self):
        """Herdr's landing decision (landing.py's ask), Shepherdr's to answer, its wait opened under its id."""
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["landing_v"] = landing.V
            t["ask"] = {"id": WAIT, "q": "Land it?", "at": 1, "by": "herdr", "landing": "a" * 40,
                        "choices": ["Merge", "Merge and file a follow-up", "One targeted fix"]}
            wait_record.open_typed(t, t["ask"])
            s.dirty = True

    def show(self):
        return self.run_cmd(self.commands.cmd_show, id=self.ref)

    def reached(self):
        [message] = self.w.got
        return message

    def test_land_fix_reaches_the_worker_and_the_task_whole(self):
        self.landing_wait()
        self.assertIn("sent to its agent", self.answer(LONG, land="fix"))
        self.assertIn(f'wait="{WAIT}">(Shepherdr asked for one targeted fix: {LONG}.', self.reached())
        v = self.show()
        self.assertEqual(v["landing_decision"]["words"], LONG)
        self.assertEqual(v["landing_fixes"][-1]["words"], LONG)

    def test_land_follow_up_reaches_the_worker_and_the_task_whole(self):
        self.landing_wait()
        self.answer(LONG, land="follow-up")
        self.assertIn(f"filed once the person says yes there: {LONG}. Say ready again", self.reached())
        v = self.show()
        self.assertEqual(v["landing_decision"]["words"], LONG)
        self.assertEqual(v["follow_ups"][-1]["finding"], LONG)

    def test_land_hold_reaches_the_worker_and_the_task_whole(self):
        self.landing_wait()
        self.answer(LONG, land="hold")
        # whole, and its own closing period not doubled (Feedback 0742d09781)
        self.assertIn(f"on hold for the person: {LONG} Say ready again", self.reached())
        self.assertEqual(self.show()["landing_decision"]["words"], LONG)

    def test_a_typed_answer_reaches_the_worker_and_the_task_whole(self):
        # the worker had it whole before too; the task kept none of it
        self.answer(LONG)
        self.assertIn(f'wait="{WAIT}">{LONG}</shepherdr-answer>', self.reached())
        [said] = self.show()["said_to"]
        self.assertEqual((said["how"], said["wait"], said["words"]), ("answer", WAIT, LONG))

    def test_a_reply_reaches_the_worker_and_the_task_whole(self):
        # the person's reply box: the worker had it whole before too; the task kept none of it
        with mock.patch.object(self.news, "person_send", self.w.plain):   # the person's words go in at once
            self.run_cmd(self.commands.cmd_reply, id=self.ref, text=LONG)
        self.assertIn(LONG, self.reached())
        [said] = self.show()["said_to"]
        self.assertEqual((said["how"], said["by"], said["words"]), ("reply", "person", LONG))


class AnAlertIsRefusedOrWhole(unittest.TestCase):
    """`alert`: its card keeps every word, its label (a toast's display) ends with the marker, and what nothing else
    would keep is refused before anything is sent."""
    _h = test_hand_up.AlertCommand
    setUp, alert, label = _h.setUp, _h.alert, _h.label
    del _h

    def test_a_hand_ups_card_keeps_the_body_whole_and_its_label_says_where_it_is(self):
        self.alert("Choose a migration plan", task=["SD-1"], wait=["w1"], body=LONG, choice=["In place"])
        self.assertEqual(self.tasks["1"]["wait"]["up"]["why"], LONG)
        body = self.label()["body"]
        self.assertTrue(body.endswith(" (cut; all of it: shepherdr-task show SD-1)"), body)
        self.assertLessEqual(len(body), alert_words.LABEL_MAX)
        self.assertTrue(LONG.startswith(body.split(" (cut;")[0]))

    def test_the_labels_marker_names_the_task_whose_card_keeps_it(self):
        # two tasks named, only SD-2's wait asked for: SD-1's card holds nothing, so the label must send you to SD-2
        self.alert("Choose a migration plan", task=["SD-1", "SD-2"], wait=["w2"], body=LONG)
        self.assertNotIn("up", self.tasks["1"]["wait"])
        self.assertEqual(self.tasks["2"]["wait"]["up"]["why"], LONG)
        self.assertTrue(self.label()["body"].endswith(" (cut; all of it: shepherdr-task show SD-2)"), self.label()["body"])

    def test_a_short_body_is_on_the_label_as_it_is(self):
        self.alert("Choose", task=["SD-1"], wait=["w1"], body="Two plans, both tested")
        self.assertEqual(self.label()["body"], "Two plans, both tested")

    def test_what_nothing_else_keeps_is_refused_before_anything_is_sent(self):
        for kw, said in (({"title": "x" * 121, "task": ["SD-1"]}, "at most 120 characters"),
                         ({"title": "Disk nearly full", "body": "y" * 301}, "at most 300 characters"),
                         ({"title": "Choose", "task": ["SD-1"], "body": "z" * 4001}, "at most 4000 characters"),
                         ({"title": "Choose", "task": ["SD-1"], "choice": ["c" * 41]}, "at most 40 characters"),
                         ({"title": "Choose", "task": ["SD-1"], "choice": list("abcde")}, "at most 4 choices")):
            with self.subTest(kw), self.assertRaisesRegex(Fail, said):
                self.alert(**kw)
            self.assertEqual(self.labels, [], "nothing sent")
            self.assertNotIn("up", self.tasks["1"]["wait"], "nothing written")

    def test_a_title_of_one_line_goes_whole(self):
        self.alert("t" * 120, task=["SD-1"], wait=["w1"])
        self.assertEqual((self.label()["title"], self.tasks["1"]["wait"]["up"]["what"]), ("t" * 120, "t" * 120))


class StoredWordsStayWhole(unittest.TestCase):
    """The other places the Assistant's or the person's words are kept: a must-fix moved to a follow-up, a hand-in
    without review, a hand-up's card."""

    class S:
        dirty = False

        def name(self, t):
            return '"Sticker book"'

        def ref(self, t):
            return "SD-1"

    def test_a_follow_up_keeps_the_words_whole(self):
        from shepherdr_task import review_records
        from cmdspace import commands
        t = {"id": 1, "worktree": "/wt", "started": 1}
        with mock.patch.object(review_records, "on", lambda t: True), \
                mock.patch.object(commands, "rounds_this_run", lambda t: [{"launch": "l1", "verdict": "must_fix", "head": "b" * 40}]), \
                mock.patch.object(review_decide, "git", lambda *a: (True, "c" * 40, "")):
            said = review_decide.follow_up(self.S(), t, "#12", LONG, "assistant")
        self.assertEqual(t["review_follow_up"]["words"], LONG)
        self.assertTrue(said.startswith(LONG + " (Herdr recorded it"), said[:40])

    def test_a_hand_in_without_review_keeps_the_persons_words_whole(self):
        t = {"id": 1, "started": 1}
        with mock.patch.object(review_without, "refused", lambda t: {"id": "l1", "agent": "codex", "sha": "d" * 40, "name": "r"}):
            said = review_without.hand_in(self.S(), t, "d" * 40, LONG, {})
        self.assertEqual(t["review_without"]["words"], LONG)
        self.assertIn(LONG, said)
        self.assertIn(LONG, review_without.note(t))

    def test_a_hand_ups_card_keeps_its_words_whole(self):
        t = test_hand_up.task(1, "w1")
        hand_up.mark([t], "a1", "Choose " + LONG, LONG)
        self.assertEqual((t["wait"]["up"]["what"], t["wait"]["up"]["why"]), ("Choose " + LONG, LONG))

    def test_a_landing_follow_up_reaches_feedback_and_its_draft_whole(self):
        import argparse
        import contextlib
        rows = {}

        @contextlib.contextmanager
        def problems():
            yield rows
        t = {"id": 1, "space": "sp1"}
        f = {"state": "intent", "finding": LONG, "head": "a" * 40}
        with mock.patch.object(feedback, "problems", problems):
            self.assertTrue(landing._advance(self.S(), t, f))
        p = rows[f["key"]]
        # the headline fits Feedback's line and says where all of it is; the details keep every word
        self.assertTrue(p["line"].endswith(" (cut; all of it: shepherdr-task show SD-1)"), p["line"])
        self.assertLessEqual(len(p["line"]), feedback.LINE_MAX)
        self.assertIn(LONG, p["details"])
        self.assertIn(LONG, p["reports"][-1]["details"])
        args = argparse.Namespace(**{k: None for k in ("title", "goal", "happened", "tried", "expected", "repro", "comment", "surface")})
        with mock.patch.object(feedback, "environment", lambda *a: {}):
            draft = feedback_post.compose(p, f["key"], p["line"], args, {}, None)
        self.assertIn(LONG, draft["body"])

    def test_the_labels_display_marker(self):
        self.assertEqual(alert_words.label_body("short", "SD-1"), "short")
        cut = alert_words.label_body(LONG, "SD-1")
        self.assertEqual((len(cut) <= alert_words.LABEL_MAX, cut.endswith("(cut; all of it: shepherdr-task show SD-1)")), (True, True))


class ThePersonsGoAheadIsKeptWhole(unittest.TestCase):
    """`reviewed --go-ahead "<their own words>"`: the person's words a refused reviewer is started again on are kept on
    its launch whole (they were cut to 2,000 characters, silently), in a code round, a design round and a round of
    several reviewers. On test_review_records' throwaway repo, task and fakes (its setUp and helpers reused)."""
    _r, _d, _e = (test_review_records.ReviewedStartsAndRecords, test_review_records.IssuesRestartsRefusalsAndDesign,
                  test_review_records.EachReviewerOnItsOwn)
    setUp, git, commit, reviewed, answer = _r.setUp, _r.git, _r.commit, _r.reviewed, _r.answer
    design, two, rows, slot_answer = _d.design, _e.two, _e.rows, _e.answer
    del _r, _d, _e
    WORDS = LONG + " " + LONG   # 3,001 characters

    def test_a_code_round(self):
        self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], None, end="error")
        self.reviewed()
        self.reviewed(go_ahead=self.WORDS)
        self.assertEqual(self.task["review_launches"][-1]["go_ahead"], self.WORDS)

    def test_a_start_hc_never_confirmed(self):
        from shepherdr_task import review_records

        def unsure(*a, **k):
            raise review_records.Unsure("hc run gave no address.")
        self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], None, end="error")
        self.reviewed()
        with mock.patch.object(review_records, "start", unsure):
            self.reviewed(go_ahead=self.WORDS)
        row = self.task["review_launches"][-1]
        self.assertEqual((row["why"], row["go_ahead"]), ("unconfirmed", self.WORDS))

    def test_a_design_round(self):
        self.commit("base")
        d = self.design()
        self.reviewed(design=d)
        self.answer(self.task["review_launches"][-1], None, end="error")
        self.reviewed(design=d)
        self.reviewed(design=d, go_ahead=self.WORDS)
        self.assertEqual(self.task["review_launches"][-1]["go_ahead"], self.WORDS)

    def test_a_round_of_several_reviewers(self):
        self.live = {"codex": ("codex -m a", None, "a"), "claude": ("claude -m b", None, "b")}
        p = mock.patch("shepherdr_task.review_slots.live_command", lambda s, t, a: self.live.get(a, (None, "not here.", None)))
        p.start()
        self.addCleanup(p.stop)
        self.two()
        self.reviewed()
        r = self.rows()
        self.slot_answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.hc.terms[r[2]["address"]].update(state="finished")   # it ended with no answer: the person's
        self.reviewed()
        self.reviewed(go_ahead=self.WORDS, reviewer=["claude"])
        self.assertEqual(self.rows()[2]["go_ahead"], self.WORDS)


if __name__ == "__main__":
    unittest.main()
