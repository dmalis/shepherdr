"""An answer reaches the worker first (dmalis/shepherdr#580).

A real task list on disk and the real held list (news.hold, held_pass, send_or_hold); only hc is faked: a worker that
rests until a message reaches it, then works until the test ends its turn. What reaches it is recorded, one entry per
message, in order. Scheduled's setUp is reused as a class attribute (never subclassed: its tests would run twice)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import contextlib
import fcntl
import io
import json
import multiprocessing
import os
import subprocess
import sys
import traceback
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import test_task_schedules  # noqa: E402

WAIT = "a1b2c3d4e5f60718"


class Worker:
    """A fake worker terminal: news goes only while it rests, a plain send any time (Claude Code queues it); either
    starts its turn. Kept in a file, so a second process (a Stop and a held pass at once) sees the same worker."""

    def __init__(self, path):
        self.path = path
        self._save("idle", [])

    def _load(self):
        with open(self.path) as f:
            d = json.load(f)
        return d["state"], d["got"]

    def _save(self, state, got):
        tmp = f"{self.path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump({"state": state, "got": got}, f)
        os.replace(tmp, self.path)

    @property
    def state(self):
        return self._load()[0]

    @state.setter
    def state(self, value):
        self._save(value, self.got)

    @property
    def got(self):
        return self._load()[1]

    def record(self, address):
        return {"address": address, "status": self.state, "labels": {"shepherdr.role": "worker"}}

    def news(self, address, text, check=True):
        state, got = self._load()
        if state != "idle":
            return False
        self._save("working", got + [text])
        return True

    def plain(self, address, text):
        self._save("working", self.got + [text])
        return True


class AnAnswerReachesTheWorkerFirst(unittest.TestCase):
    _s = test_task_schedules.Scheduled
    run_cmd, add, task = _s.run_cmd, _s.add, _s.task
    del _s

    def setUp(self):
        test_task_schedules.Scheduled.setUp(self)
        import shepherdr_task.asks as asks
        from cmdspace import commands
        import shepherdr_task.news as news
        from shepherdr_task import overrides, review_decide
        self.asks, self.commands, self.news = asks, commands, news
        self.w, self.me, self.rounds = Worker(os.path.join(self.tmp, "worker.json")), {"shepherdr.role": "coordinator"}, 1
        patches = [
            mock.patch.object(news, "HELD", os.path.join(self.tmp, ".held.json")),
            mock.patch.object(news, "hc_json", lambda *a: self.w.record(a[1]) if len(a) > 1 else None),
            mock.patch.object(news, "front", lambda k: "agent" if k else "gone"),
            mock.patch.object(news, "typing", lambda address, k=None, there=None: False),
            mock.patch.object(news, "asking", lambda k: False),
            mock.patch.object(news, "codex_busy", lambda k: False),
            mock.patch.object(news, "waits_for_news", lambda k: (k or {}).get("status") != "idle"),
            mock.patch.object(news, "news_send", self.w.news),
            mock.patch.object(news, "plain_send", self.w.plain),
            mock.patch.object(asks, "own_core_check", lambda: None),
            mock.patch.object(asks, "caller", lambda: self.me),
            mock.patch.object(asks, "worker_of", lambda s, t: "t1"),
            mock.patch.object(commands, "caller_labels", lambda: self.me),
            mock.patch.object(commands, "workers", lambda s, t: [{"address": "t1"}]),
            # its review: `rounds` allowed (or its --set review.rounds), all of them used, plus what review-more added
            mock.patch.object(commands, "review_limits",
                              lambda s, t: (True, int((t.get("set") or {}).get("review_rounds") or self.rounds)
                                            + int(t.get("review_rounds_added") or 0))),
            mock.patch.object(commands, "rounds_used", lambda t: self.rounds),
            # dmalis/shepherdr#617: these rounds are the Assistant's own, so its settings allow them (and it decides)
            mock.patch.object(overrides, "allowance", lambda s, t: (10, "all")),
            mock.patch.object(review_decide, "route", lambda s, t: "assistant"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.ref = self.add("Sticker book", here=True)["ref"]
        # dmalis/shepherdr#730: Final check is kept only by tasks briefed before it went; these tests are of such a task
        self.edit(state="running", started=1, agents=[{"address": "t1", "agent": "claude", "at": 1}],
                  brief_final_check={"on": False})
        self.open_review_wait()

    def edit(self, **kw):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(self.ref).update(kw)
            s.dirty = True

    def open_review_wait(self, wid=WAIT):
        """Herdr's used-up review wait (review_decide.wait's shape): a typed ask by Herdr, its wait opened under its id."""
        from shepherdr_task import wait_record
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["ask"] = {"id": wid, "q": "Review is used up and the last final check found a must-fix. Add a round?",
                        "at": 1, "by": "herdr", "review": "none"}
            wait_record.open_typed(t, t["ask"])
            s.dirty = True

    def say(self, fn, **kw):
        """Runs a command as the Assistant would, its words back."""
        base = dict(folder=self.folder, json=False, id=self.ref, text="", wait=WAIT, settled=False, follow_up=None,
                    review_more=False, final_check=None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fn(argparse.Namespace(**{**base, **kw}))
        return out.getvalue()

    def review_more(self):
        return self.say(self.commands.cmd_review_more)

    def answer(self, text="", **kw):
        return self.say(self.asks.cmd_answer, text=text, **kw)

    def turn_ends(self):
        """The worker's turn ends; the scheduler's next held pass runs."""
        self.w.state = "idle"
        self.news.held_pass({})

    def held(self):
        with self.news.held_messages() as held:
            return [x["text"] for x in held.get("t1") or []]

    # ---- the reported order ---------------------------------------------------------------------------------------

    def test_review_more_then_answer_reach_it_as_one_message_the_answer_first(self):
        """The repro (feedback dec720318f): the Assistant runs review-more, then answers the wait with the scope. Before,
        review-more's notice started the worker's turn and the answer came after it; now both come in one message,
        the answer first."""
        said = self.review_more()
        self.assertIn(f"waits for your answer to its wait {WAIT}", said)
        self.assertEqual(self.w.got, [], "nothing goes ahead of the answer")
        said = self.answer("Fix findings 1 and 2 only; 3 and 4 move to a follow-up.")
        self.assertIn("sent to its agent", said)
        [message] = self.w.got
        answer, notice = message.split("\n\n", 1)
        self.assertTrue(answer.startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Fix findings 1 and 2 only'), answer)
        self.assertTrue(notice.startswith("Your Assistant added one review round"), notice)
        self.assertEqual(self.held(), [])

    def test_review_more_alone_goes_once_the_wait_is_settled(self):
        self.review_more()
        self.turn_ends()
        self.assertEqual(self.w.got, [], "still held: its wait is open")
        self.answer(settled=True)
        [message] = self.w.got
        self.assertTrue(message.startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}" settled="1">'), message)
        self.assertIn("Your Assistant added one review round", message)

    def test_review_more_alone_goes_once_the_wait_closes(self):
        self.review_more()
        self.turn_ends()
        self.assertEqual(self.w.got, [])
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:   # the worker moved on, the person stopped
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        self.turn_ends()
        [message] = self.w.got
        self.assertTrue(message.startswith("Your Assistant added one review round"), message)

    def inferred_wait(self, wid="b" * 16):
        """Out of review rounds with no typed ask: the reply wait Herdr inferred from a quiet worker (review_out)."""
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t.pop("ask")
            t["review_out"] = 1
            t["wait"] = {"id": wid, "gen": 2, "kind": "reply", "why": "Out of review rounds", "mark": "rounds:",
                         "first": 1, "deadline": 2}
            s.dirty = True
        return wid

    def test_an_inferred_wait_holds_it_too(self):
        """Review finding: an inferred wait is answered by `answer --wait` too, so it holds review-more's notice."""
        wid = self.inferred_wait()
        said = self.review_more()
        self.assertIn(f"waits for your answer to its wait {wid}", said)
        self.turn_ends()
        self.assertEqual(self.w.got, [])
        self.answer("Fix the draft loss only.", wait=wid)
        [message] = self.w.got
        answer, notice = message.split("\n\n", 1)
        self.assertTrue(answer.startswith(f'<shepherdr-answer task="{self.ref}" wait="{wid}">Fix the draft loss only.'))
        self.assertTrue(notice.startswith("Your Assistant added one review round"), notice)

    def test_an_inferred_wait_that_closes_lets_it_go(self):
        """No answer: once the wait closes (its worker moved on), the notice goes alone."""
        self.inferred_wait()
        self.review_more()
        self.turn_ends()
        self.assertEqual(self.w.got, [])
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        self.turn_ends()
        [message] = self.w.got
        self.assertTrue(message.startswith("Your Assistant added one review round"), message)

    def test_herdrs_next_pass_keeps_an_inferred_wait_answerable(self):
        """Final check's finding: review-more clears review_out, and Herdr's wait tracker read the quiet worker as a new
        wait, so the id review-more named was refused. It is now a typed ask by Herdr under that id: the tracker keeps
        it, and the answer to it brings the notice."""
        from shepherdr_task import wait_record
        wid = self.inferred_wait()
        self.review_more()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.assertNotIn("review_out", t)
            wait_record.track(t, {"status": "needs", "needs": "reply", "why": "Waiting on the Assistant."}, [])
            self.assertEqual(wait_record.open_wait(t)["id"], wid)
            s.dirty = True
        self.turn_ends()
        self.assertEqual(self.w.got, [])
        self.assertIn("answered; sent to its agent", self.answer("Fix the draft loss only.", wait=wid))
        [message] = self.w.got
        self.assertTrue(message.startswith(f'<shepherdr-answer task="{self.ref}" wait="{wid}">Fix the draft loss only.'))
        self.assertIn("Your Assistant added one review round", message)

    # ---- one unit, whatever happens between -------------------------------------------------------------------------

    def test_a_settings_notice_behind_a_held_answer_waits_out_the_persons_stop(self):
        """Final check's finding: answer held (the worker works), then edit --set, then the person's Stop: the settings
        notice joins the answer's own entry, so nothing goes until they carry it on; then one message, answer first."""
        self.edit(review_records=True, mode="worktree", set={"final_check": "on"})
        self.w.state = "working"
        self.answer("Fix 1 and 2.")
        out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=off", "review.rounds=2"])
        self.assertEqual(out["worker_told"], "Its worker is told right after your answer.")
        [entry] = self.held()
        self.edit(stopped_by="you")
        self.news.hold("t1", "A GitHub news line.", "news")
        self.turn_ends()
        self.assertEqual(self.w.got, [], "nothing goes while the answer waits for the person's go")
        self.edit(stopped_by=None)
        self.turn_ends()
        answer, notice, github = self.w.got[0].split("\n\n")
        self.assertTrue(answer.startswith("<shepherdr-answer"))
        self.assertIn("Final check is now off", notice)
        self.assertEqual(github, "A GitHub news line.")

    def test_a_settings_notice_never_goes_onto_a_question(self):
        """Final check's finding: the settings notice goes through held_pass's guards (a question or permission card
        its chat hook holds), never typed at once."""
        self.edit(review_records=True, mode="worktree")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        with mock.patch.object(self.news, "asking", lambda k: True):
            out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=on"])
        self.assertEqual(out["worker_told"], "Its worker is told once it rests.")
        self.assertEqual(self.w.got, [])
        self.turn_ends()
        [message] = self.w.got
        self.assertIn("Final check is now on", message)

    def test_a_settings_notice_on_its_own_waits_out_the_persons_stop(self):
        """Last final check's finding: no wait, no answer held, the worker busy: edit --set, then the person's Stop. The
        notice never starts a turn they stopped; it goes once they carry it on, or with the agent they restart."""
        from shepherdr_task.news import take_kept
        self.edit(review_records=True, mode="worktree")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        self.w.state = "working"
        self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=on"])
        self.edit(stopped_by="you")
        self.turn_ends()
        self.assertEqual(self.w.got, [], "nothing wakes a worker the person stopped")
        self.assertIn("Final check is now on", take_kept(self.key()), "its restart takes it")

    def test_a_settings_notice_whose_answer_just_went_is_held_on_its_own(self):
        """Last final check's follow-up: the answer it would join went out between the check and the lock: no error,
        the notice is held on its own, after it."""
        from shepherdr_task import answer_first
        self.edit(review_records=True, mode="worktree")
        with mock.patch.object(answer_first, "pending", lambda t: None), \
                mock.patch.object(answer_first, "answer_held", lambda address: True):
            out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=on"])
        self.assertEqual(out["worker_told"], "Its worker is told once it rests.")
        [message] = self.w.got
        self.assertIn("Final check is now on", message)

    def crash_before_the_save(self, **kw):
        """`answer` dies after it held its message and before the task list is saved."""
        with mock.patch.object(self.store_mod.Store, "save", side_effect=RuntimeError("killed")):
            with self.assertRaises(RuntimeError):
                self.answer("Fix 1 and 2.", **kw)
        self.assertNotIn("answer", self.task(self.ref)["wait"], "nothing saved")

    def test_a_crash_between_queue_and_save_sends_nothing_and_a_rerun_sends_it_once(self):
        """The Assistant's (3): the answer and its round go only once their decision is saved. A crash before the
        save leaves them held, not sent; the same command again saves it and they go, once."""
        self.crash_before_the_save(review_more=True)
        self.assertEqual(len(self.held()), 1, "held: a crash after the save would never lose it")
        self.turn_ends()
        self.assertEqual(self.w.got, [], "never ahead of its saved decision")
        self.assertIn("sent to its agent", self.answer("Fix 1 and 2.", review_more=True))
        [message] = self.w.got
        self.assertTrue(message.startswith("<shepherdr-answer"))
        self.assertEqual(message.count("one review round added"), 1)
        self.assertEqual(self.task(self.ref)["review_rounds_added"], 1)
        self.assertEqual(self.held(), [])

    def test_a_crashed_answer_whose_wait_closed_is_dropped(self):
        """Never saved, and its wait is over (the worker moved on): that answer never took, so it never goes."""
        self.crash_before_the_save()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        self.turn_ends()
        self.assertEqual(self.w.got, [])
        self.assertEqual(self.held(), [])

    def test_a_crashed_answer_is_not_taken_by_a_restart(self):
        from shepherdr_task.news import take_kept
        self.crash_before_the_save()
        self.assertIsNone(take_kept(self.key(), ["t1"], [], self.task(self.ref)))
        self.assertEqual(len(self.held()), 1)

    def test_a_crashed_worker_s_answer_keeps_the_settings_notice(self):
        """Final check's finding: no worker runs (a crash) and its typed wait is still answerable: the settings notice,
        held behind the wait at its last agent's address, comes inside the answer kept for its next agent."""
        from shepherdr_task.news import take_kept
        self.edit(review_records=True, mode="worktree", set={"final_check": "on"}, stopped_by="crash")
        with mock.patch.object(self.commands, "workers", lambda s, t: []), \
                mock.patch.object(self.asks, "worker_of", lambda s, t: None):
            out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=off"])
            self.assertIn(f"once you answer its wait {WAIT}", out["worker_told"])
            self.assertIn("kept for its next one", self.answer("Fix 1 and 2."))
        text = take_kept(self.key())
        self.assertLess(text.index("<shepherdr-answer"), text.index("Final check is now off"))
        self.assertEqual(self.held(), [])

    def test_the_answer_and_its_notices_are_one_held_entry(self):
        """Review finding: never two entries a pass could split. review-more's notice, held behind the wait, goes inside
        the answer's own entry; so does the one-command form's."""
        self.w.state = "working"
        self.review_more()
        self.answer("Fix 1 and 2.")
        [entry] = self.held()
        self.assertTrue(entry.startswith("<shepherdr-answer"))
        self.assertIn("Your Assistant added one review round", entry)

    def test_the_persons_stop_holds_the_whole_answer(self):
        """Review finding: answer --review-more while the worker works, then the person's Stop: nothing goes, not even
        the round's notice, until they carry it on; then both in one message, the answer first."""
        self.w.state = "working"
        self.answer("Fix 1 and 2.", review_more=True)
        self.edit(stopped_by="you")
        self.turn_ends()
        self.assertEqual(self.w.got, [], "a stopped task gets nothing")
        self.edit(stopped_by=None)
        self.turn_ends()
        [message] = self.w.got
        self.assertTrue(message.startswith("<shepherdr-answer"))
        self.assertIn("Your Assistant added one review round", message)

    def test_a_notice_behind_a_wait_waits_while_the_person_stopped_the_task(self):
        self.review_more()
        self.edit(stopped_by="you")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:   # their Stop pauses the wait
            s.find(self.ref)["wait"]["outcome"] = {"how": "paused", "at": 2}
            s.dirty = True
        self.turn_ends()
        self.assertEqual(self.w.got, [])

    # ---- a restarted worker ----------------------------------------------------------------------------------------

    def test_a_restart_leaves_it_for_the_answer(self):
        """Review finding: resume or switch takes what was kept for the task into its new agent's first message, but
        not a notice whose wait is still open: that one comes with the answer, at the new worker's address."""
        from shepherdr_task.news import take_kept
        self.review_more()
        t, key = self.task(self.ref), self.key()
        self.assertIsNone(take_kept(key, ["t1"], [], t))
        self.assertEqual(len(self.held()), 1)
        self.answer("Fix 1 and 2.")
        [message] = self.w.got
        self.assertTrue(message.startswith("<shepherdr-answer"))
        self.assertIn("Your Assistant added one review round", message)

    def test_once_its_wait_closes_it_goes_to_the_new_worker(self):
        self.review_more()
        agents = self.task(self.ref)["agents"]
        self.edit(agents=agents + [{"address": "t2", "agent": "claude", "at": 2}])
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        sent = []
        with mock.patch.object(self.news, "news_send", lambda a, text, check=True: sent.append((a, text)) or True):
            self.turn_ends()
        [(to, text)] = sent
        self.assertEqual(to, "t2")
        self.assertTrue(text.startswith("Your Assistant added one review round"))

    def key(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return s.key(s.find(self.ref))

    # ---- edit --set final_check / review.rounds ----------------------------------------------------------------------

    def test_edit_set_tells_the_worker_after_the_answer(self):
        """Review finding: with the wait open, `edit --set final_check=off --set review.rounds=2` tells the worker, right
        after the answer to it, in the same message."""
        self.edit(review_records=True, mode="worktree", set={"final_check": "on"})
        out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=off", "review.rounds=2"])
        self.assertIn(f"once you answer its wait {WAIT}", out["worker_told"])
        self.assertEqual(self.w.got, [])
        self.answer("Fix 1 and 2.")
        [message] = self.w.got
        answer, notice = message.split("\n\n", 1)
        self.assertTrue(answer.startswith("<shepherdr-answer"))
        self.assertIn("Final check is now off", notice)
        self.assertIn("it may now use 2 review rounds (was 1)", notice)

    def test_edit_set_with_no_wait_tells_it_at_once_and_other_sets_say_nothing(self):
        self.edit(review_records=True, mode="worktree")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["proof=off"])
        self.assertNotIn("worker_told", out)
        out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=on"])
        self.assertEqual(out["worker_told"], "Its worker is told once it rests.")
        [message] = self.w.got
        self.assertTrue(message.startswith('Your Assistant changed "Sticker book"\'s review settings: Final check is now on'),
                        message)

    # ---- dmalis/shepherdr#775: the person's Try again on a held reviewer ------------------------------------------

    def worker_asks(self, q, choices=("Try Claude Code again", "Hand in without review"), wid="c" * 16):
        """The worker's own typed ask (shepherdr-task ask), open: no `by`, as asks.cmd_ask writes it."""
        from shepherdr_task import wait_record
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["ask"] = {"id": wid, "q": q, "choices": list(choices), "at": 1}
            wait_record.open_typed(t, t["ask"])
            s.dirty = True
        return wid

    def tap(self):
        """Try again's notice told as the person's card does (review_records.tell, no terminal)."""
        from shepherdr_task import review_records
        self.me = {}
        args = argparse.Namespace(folder=self.folder, json=False, id=self.ref)
        return review_records.tell(args, "The person tapped Try again on your reviewer's card: Herdr started Claude "
                                         "Code again.", "claude")

    def test_try_again_answers_the_workers_review_question_and_reaches_it(self):
        """The review found the tap's notice held behind the worker's own open question about that reviewer (zero
        messages reached it) while the command said "told": the tap is that question's answer, the person's."""
        wid = self.worker_asks("Claude Code ended without a verdict. Try it again or hand in without review?")
        to, how = self.tap()
        self.assertEqual((to, how), ("t1", f"answer:{wid}"))
        [message] = self.w.got
        self.assertTrue(message.startswith(f'<shepherdr-answer task="{self.ref}" wait="{wid}">The person tapped Try '
                                           "again"), message)
        self.assertEqual(self.held(), [])
        t = self.task(self.ref)
        self.assertEqual(t["ask"]["outcome"]["how"], "answered")
        self.assertEqual(t["wait"]["answer"]["how"], "answered")
        self.assertEqual([(r["how"], r["by"]) for r in t["said_to"]], [("answer", "person")], "kept as the person's")

    def test_try_again_never_answers_another_question_and_never_says_told_then(self):
        """A question about something else stays the Assistant's: the notice waits behind it, said as held."""
        self.worker_asks("Should the sticker grid use 3 columns or 4?", ("3 columns", "4 columns"))
        to, how = self.tap()
        self.assertEqual((to, how), ("t1", "held"))
        self.assertEqual(self.w.got, [])
        self.assertIsNone(self.task(self.ref)["ask"].get("outcome"))
        # Herdr's own used-up review wait (setUp's) is not the worker's: not answered by a tap either
        self.open_review_wait()
        self.assertEqual(self.tap()[1], "held")
        self.assertIsNone(self.task(self.ref)["ask"].get("outcome"))

    def test_the_answer_goes_before_what_was_sent_while_it_waited(self):
        """f103e3023c's shape: the answer is held (the worker works); a later message for it waits behind it."""
        self.w.state = "working"
        said = self.answer("Add a round; fix the linked-machine must-fix only.")
        self.assertIn("held for its agent until its turn ends", said)
        said = self.review_more()   # the wait is answered now: held behind the answer still on its way
        self.assertIn("waits behind your answer", said)
        self.assertEqual(self.news.send_or_hold("t1", "A plain message from another agent."), "held")
        self.assertEqual(self.w.got, [], "nothing typed into its turn ahead of the answer")
        self.turn_ends()
        self.assertTrue(self.w.got[0].startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Add a round'))
        self.assertIn("Your Assistant added one review round", self.w.got[0], "the same message")
        self.turn_ends()
        self.assertEqual(self.w.got[1:], ["A plain message from another agent."])

    def test_a_held_answer_goes_first_whatever_was_held_before_it(self):
        from shepherdr_task.news import hold
        hold("t1", '<shepherdr-github task="x">checks failed</shepherdr-github>', "news")
        hold("t1", "<shepherdr-answer task=\"x\" wait=\"w\">Do this.</shepherdr-answer>", "news")
        hold("t1", "An agent's message.", "send")
        self.w.state = "working"
        self.news.held_pass({})
        self.assertEqual(self.w.got, [], "a plain send waits too while an answer can't go")
        self.turn_ends()
        # the news first, the answer at its head; the agent's message after it (Claude Code queues it in that turn)
        self.assertEqual(self.w.got, ['<shepherdr-answer task="x" wait="w">Do this.</shepherdr-answer>\n\n'
                                      '<shepherdr-github task="x">checks failed</shepherdr-github>', "An agent's message."])

    def test_kept_for_its_next_agent_the_answer_first(self):
        from shepherdr_task.news import hold, take_kept
        hold("t1", "Your Assistant added one review round.", "news", task="app#1")
        hold("t1", '<shepherdr-answer task="x" wait="w">Only 1 and 2.</shepherdr-answer>', "news", task="app#1")
        text = take_kept("app#1")
        self.assertLess(text.index("<shepherdr-answer"), text.index("Your Assistant added"))

    # ---- one command: answer --review-more / --final-check --------------------------------------------------------

    def test_answer_with_review_more_adds_the_round_and_sends_both_answer_first(self):
        said = self.answer("Fix only 1 and 2; 3 and 4 move to #600.", review_more=True)
        self.assertIn("sent to its agent", said)
        self.assertEqual(self.task(self.ref)["review_rounds_added"], 1)
        [message] = self.w.got
        answer, notice = message.split("\n\n", 1)
        self.assertIn("Fix only 1 and 2; 3 and 4 move to #600. (Herdr recorded it: one review round added, 2 in all.)", answer)
        self.assertTrue(answer.startswith("<shepherdr-answer"))
        self.assertTrue(notice.startswith("Your Assistant added one review round to \"Sticker book\": 2 in all."), notice)
        self.assertTrue(self.task(self.ref)["wait"]["answer"])

    def test_answer_with_review_more_and_no_words(self):
        self.answer(review_more=True)
        self.assertIn("(Herdr recorded it: one review round added, 2 in all.)</shepherdr-answer>", self.w.got[0])

    def test_answer_with_review_more_refused_records_nothing(self):
        self.rounds = 1
        with mock.patch.object(self.commands, "rounds_used", lambda t: 0):
            with self.assertRaises(self.Fail) as e:
                self.answer("Fix it.", review_more=True)
        self.assertIn("has used 0 of 1 review rounds", str(e.exception))
        t = self.task(self.ref)
        self.assertNotIn("answer", t["wait"])
        self.assertNotIn("review_rounds_added", t)
        self.assertEqual(self.w.got, [])
        for kw, words in (({"review_more": True, "settled": True}, "--review-more is an answer of its own"),
                          ({"review_more": True, "follow_up": "#5"}, "Give one decision"),
                          ({"final_check": "off", "review_more": True}, "Give one decision"),
                          ({"final_check": "maybe"}, "--final-check is on or off")):
            with self.assertRaises(self.Fail) as e:
                self.answer(**kw)
            self.assertIn(words, str(e.exception))

    def test_answer_with_final_check_off(self):
        self.me = {}   # dmalis/shepherdr#617: a task's Final check is the person's (their card's answer)
        self.edit(review_records=True, mode="worktree", set={"final_check": "on"})
        self.answer("Fix 1 and 2, then hand it in.", final_check="off")
        t = self.task(self.ref)
        self.assertEqual(t["set"]["final_check"], "off")
        [message] = self.w.got
        self.assertIn("Fix 1 and 2, then hand it in. (Herdr recorded it: Final check is off: once your rounds are used, "
                      "ready takes your last commit without another check", message)
        # a task whose reviews Herdr doesn't record has no final check to turn off
        self.edit(review_records=False)
        self.open_review_wait("f" * 16)
        with self.assertRaises(self.Fail) as e:
            self.answer("x", wait="f" * 16, final_check="off")
        self.assertIn("Final check doesn't apply", str(e.exception))

    def test_review_more_from_the_task_s_own_agent_is_refused_either_way(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.me = {"shepherdr.task": s.key(s.find(self.ref)), "shepherdr.role": "worker"}
        with self.assertRaises(self.Fail):
            self.review_more()
        with self.assertRaises(self.Fail):
            self.answer("x", review_more=True)
        self.assertEqual(self.w.got, [])

    # ---- dmalis/shepherdr#591: the three races, each window forced ----------------------------------------------------

    BOUND = 20  # seconds any barrier waits: a timeout is a failed test, never evidence of a race

    def test_stop_holds_back_a_held_pass_that_comes_while_it_is_recorded(self):
        """Race 1: the person's Stop and a held pass in two processes on the same store. Stop's interrupt rests the
        worker and Stop pauses before its save; the pass runs then. Before, it read no Stop on disk and the held answer
        started a turn after the Stop; now it waits for Stop's save, sends nothing, and the answer stays held until the
        person carries on (their reply), then goes once."""
        from shepherdr_task import agents
        self.w.state = "working"
        self.answer("Fix 1 and 2.", review_more=True)
        self.assertEqual(len(self.held()), 1)
        ctx = multiprocessing.get_context("fork")
        paused, reached, results = ctx.Event(), ctx.Event(), ctx.Queue()
        how = ctx.Array("c", 16)
        worker = {"address": "t1", "turn": 3, "status": "working", "labels": {"shepherdr.role": "worker"}}

        def interrupt(args, **kw):
            if args[:2] == ["hc", "interrupt"]:
                self.w.state = "idle"   # its turn ended: a held pass would find it resting
                return subprocess.CompletedProcess(args, 0, json.dumps({"outcome": "stopped"}), "")
            return subprocess.CompletedProcess(args, 0, "", "")

        real_save = self.store_mod.Store.save

        def save(s):
            if self.w.state == "idle" and not paused.is_set():
                paused.set()   # interrupted, not yet saved: the window
                if not reached.wait(self.BOUND):
                    raise AssertionError("the held pass never reached the delivery boundary")
            return real_save(s)

        def stop():
            with mock.patch.object(self.commands, "run", interrupt), \
                    mock.patch.object(self.commands, "live_agents", lambda key: [worker]), \
                    mock.patch.object(self.commands, "detail", lambda k: k), \
                    mock.patch.object(self.commands, "view", lambda *a, **k: {}), \
                    mock.patch.object(self.store_mod.Store, "save", save):
                self.say(self.commands.cmd_stop, untrusted=False)

        real_flock, real_send = fcntl.flock, self.news.news_send

        def flock(f, op):
            # the pass at the held list's lock: blocked there (Stop holds it), or through to the send below
            if op == fcntl.LOCK_EX and str(getattr(f, "name", "")).endswith(".held.json.lock"):
                try:
                    return real_flock(f, op | fcntl.LOCK_NB)
                except BlockingIOError:
                    how.value = b"blocked"
                    reached.set()
            return real_flock(f, op)

        def send(address, text, check=True):
            how.value = b"sent"
            reached.set()
            return real_send(address, text, check)

        def held_pass():
            if not paused.wait(self.BOUND):
                raise AssertionError("Stop never reached its save")
            with mock.patch.object(fcntl, "flock", flock), mock.patch.object(self.news, "news_send", send):
                self.news.held_pass({})

        def child(name, fn):
            try:
                fn()
                results.put((name, "ok"))
            except BaseException:  # noqa: BLE001  (any error is the test's failure, reported to it)
                results.put((name, traceback.format_exc()))

        procs = [ctx.Process(target=child, args=(n, fn)) for n, fn in (("stop", stop), ("pass", held_pass))]
        for p in procs:
            p.start()
        got = dict(results.get(timeout=self.BOUND * 2) for _ in procs)
        for p in procs:
            p.join(self.BOUND)
            self.assertEqual(p.exitcode, 0)
        self.assertEqual(got, {"stop": "ok", "pass": "ok"}, "both children ran through")
        self.assertEqual(self.w.got, [], "no held message starts a turn the person stopped")
        self.assertEqual(how.value, b"blocked", "the pass waited for Stop's save")
        t = self.task(self.ref)
        self.assertEqual((t["stopped_by"], t["stopped_turns"]), ("you", {"t1": 3}), "Stop saved")
        self.assertEqual(len(self.held()), 1, "the answer stays held")
        # the scheduler keeps it stopped: no new turn since (agents.carried_on)
        self.assertFalse(agents.carried_on(t, [{**worker, "status": "idle"}]))
        self.turn_ends()
        self.assertEqual(self.w.got, [], "still held while stopped")
        # the person carries on: their reply, then the answer once its turn ends
        with mock.patch.object(self.news, "run", lambda args, **kw: subprocess.CompletedProcess(
                args, 0 if self.w.plain(args[2], args[3]) else 1, "", "")), \
                mock.patch.object(self.commands, "view", lambda *a, **k: {}):
            self.say(self.commands.cmd_reply, text="Carry on.", space=None, agent=None, argv=None)
        self.assertEqual(self.w.got, ["Carry on."])
        self.turn_ends()
        self.turn_ends()
        self.assertEqual(len(self.w.got), 2)
        self.assertTrue(self.w.got[1].startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Fix 1 and 2.'))
        self.assertEqual(self.w.got[1].count("Your Assistant added one review round"), 1)
        self.assertEqual(self.held(), [])

    def pass_during_save(self, lookup=None):
        """`answer` with a held pass forced right after it staged its entry and before its save (the worker rests).
        lookup: answer_first._task during that pass (a list that can't be read: lambda key: None). -> what reached the
        worker in that pass."""
        from shepherdr_task import answer_first
        real_save, seen = self.store_mod.Store.save, []

        def save(s):
            if not seen and self.held():
                with mock.patch.object(answer_first, "_task", lookup or answer_first._task):
                    self.news.held_pass({})
                seen.append(list(self.w.got))
            return real_save(s)

        with mock.patch.object(self.store_mod.Store, "save", save):
            self.answer("Fix 1 and 2.", review_more=True)
        return seen[0]

    def test_a_pass_before_the_save_sends_nothing(self):
        """Race 2, the gate #580 left: a readable, unchanged task list holds the staged answer back until its save."""
        self.assertEqual(self.pass_during_save(), [])
        [message] = self.w.got
        self.assertTrue(message.startswith("<shepherdr-answer"))
        self.assertEqual(self.held(), [])

    def test_a_pass_before_the_save_with_no_task_list_sends_nothing(self):
        """Race 2: a task lookup that fails is no proof of a save. Before, it let the answer go ahead of its decision."""
        self.assertEqual(self.pass_during_save(lambda key: None), [], "no proof of a save: nothing goes")
        [message] = self.w.got
        self.assertEqual(message.count("one review round added"), 1)
        self.assertEqual(self.held(), [])

    def test_a_retry_with_other_words_and_decision_sends_only_what_was_saved(self):
        """Race 2: the save fails; the Assistant answers again with other words and another decision. Only the saved
        words and decision go, once, with the notice that waited behind the wait (saved on its own) after them."""
        self.me = {}   # dmalis/shepherdr#617: a task's Final check is the person's (their card's answer)
        self.edit(review_records=True, mode="worktree", set={"final_check": "on"})
        out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["review.rounds=2"])
        self.assertIn(f"once you answer its wait {WAIT}", out["worker_told"])
        self.w.state = "working"
        self.crash_before_the_save(final_check="off")
        self.assertEqual(self.task(self.ref)["set"]["final_check"], "on", "the failed try's decision wasn't saved")
        self.answer("Only fix 1.", final_check="on")
        self.turn_ends()
        self.turn_ends()
        message = "\n\n".join(self.w.got)
        self.assertNotIn("Fix 1 and 2", message, "the unsaved try never goes")
        self.assertNotIn("Final check is off", message, "nor its decision")
        self.assertEqual(len(self.w.got), 1, "one message")
        answer, notice = message.split("\n\n")
        self.assertTrue(answer.startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Only fix 1. (Herdr recorded it: '
                                          "Final check is on.)"), answer)
        self.assertIn("it may now use 2 review rounds (was 1)", notice)
        self.assertEqual(self.task(self.ref)["set"]["final_check"], "on")
        self.assertEqual(self.held(), [])

    def test_an_unsaved_answer_that_never_took_gives_its_notices_back(self):
        """Race 2: an unsaved try's entry took the notice held behind its wait; the wait then closes unanswered. The
        try is dropped, the notice goes on its own."""
        self.review_more()
        self.crash_before_the_save()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1, "the notice it took goes on its own")
        [message] = self.w.got
        self.assertTrue(message.startswith("Your Assistant added one review round"), message)
        self.assertNotIn("<shepherdr-answer", message)
        self.assertEqual(self.held(), [])

    def test_every_held_entry_and_each_notice_inside_one_has_its_own_id(self):
        """dmalis/shepherdr#597: the overdue list keys a held message by its id; a notice kept inside an unsaved answer
        (given back by prune) carries one too, made where it was held (news.held_item)."""
        self.w.state = "working"
        self.answer("Fix 1 and 2.")   # saved, still held: its worker is busy
        self.review_more()             # a notice after it: inside its entry
        entries = self.held_entries()
        notices = [n for x in entries for n in x.get("notices") or []]
        self.assertTrue(notices, "the round's notice is kept inside the answer's entry")
        ids = [x.get("id") for x in entries + notices]
        self.assertTrue(all(ids), ids)
        self.assertEqual(len(set(ids)), len(ids))

    def test_a_restart_never_takes_an_answer_only_its_record_in_memory_holds(self):
        """Race 2: take_kept gets the task as its restart holds it in memory, where an answer may be set that its save
        never wrote. Only the list on disk proves the save."""
        from shepherdr_task.news import take_kept
        self.crash_before_the_save(review_more=True)
        [entry] = self.held_entries()
        t = self.task(self.ref)
        t["wait"]["answer"] = {"at": 1, "how": "answered", **({"token": entry["token"]} if entry.get("token") else {})}
        self.assertIsNone(take_kept(self.key(), ["t1"], [], t))
        self.assertEqual(len(self.held()), 1)

    def test_a_saved_answer_whose_wait_was_replaced_still_goes_once(self):
        """Race 3: the answer is saved while the worker works; a newer wait takes the record (the worker asked again)
        before the held pass. Before, the answer was dropped unseen; now it goes once, its round's notice with it, and
        the new wait stays as it is."""
        self.w.state = "working"
        self.answer("Fix 1 and 2.", review_more=True)
        self.open_review_wait("c" * 16)   # wait_record.open_typed, as shepherdr-task ask opens one
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1, "the saved answer goes, never dropped")
        [message] = self.w.got
        self.assertTrue(message.startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Fix 1 and 2.'), message)
        self.assertEqual(message.count("Your Assistant added one review round"), 1)
        w = self.task(self.ref)["wait"]
        self.assertEqual((w["id"], w["prev"]["id"]), ("c" * 16, WAIT))
        self.assertNotIn("answer", w, "the new wait is open, unanswered")
        self.assertTrue(w["prev"]["answer"]["at"], "the replaced wait keeps its answer")
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1, "never twice")
        self.assertEqual(self.held(), [])

    def test_a_saved_answer_to_a_hidden_ask_survives_the_next_ask(self):
        """Round 1's finding: the worker's ask, hidden behind a conflict, is answered (its own id) while the worker
        works; the worker then asks again, which takes the ask record. The answer still goes once, its round with it."""
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:   # a conflict's wait hides the ask
            t = s.find(self.ref)
            t["wait"] = {"id": "d" * 16, "gen": 2, "kind": "attention", "why": "It conflicts with main.",
                         "mark": "attention:conflict", "first": 1, "deadline": 2}
            t["ask"]["hidden"] = 1
            s.dirty = True
        self.w.state = "working"
        self.answer("Fix 1 and 2.", review_more=True)
        self.me = {"shepherdr.task": self.key(), "shepherdr.role": "worker"}
        self.say(self.asks.cmd_ask, question="Rebase now or after the fix?", choice=None)
        self.assertNotEqual(self.task(self.ref)["ask"]["id"], WAIT, "the new ask took the record")
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1, "the saved answer goes, never dropped")
        self.assertTrue(self.w.got[0].startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Fix 1 and 2.'))
        self.assertEqual(self.w.got[0].count("Your Assistant added one review round"), 1)
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1, "never twice")
        self.assertEqual(self.task(self.ref)["ask"]["prev"]["id"], WAIT, "the new ask keeps the answered one's")

    def test_a_review_question_carries_the_rounds_left(self):
        """Layer 8 (#832; Feedback 5436948293, 39014cd4bc): a worker's question about its review tells the Assistant
        the rounds used and left as ready counts them, so its answer never promises a round that isn't there"""
        self.me = {"shepherdr.task": self.key(), "shepherdr.role": "worker"}
        self.say(self.asks.cmd_ask, question="Run one more review round on the fix?", choice=None)
        q = self.task(self.ref)["ask"]["q"]
        self.assertRegex(q, r"Review rounds as Shepherdr counts them: \d+ of \d+ used")
        self.say(self.asks.cmd_ask, question="Rebase now or after the fix?", choice=None)
        self.assertNotIn("Review rounds", self.task(self.ref)["ask"]["q"], "only a question about its review")

    def test_a_notice_joined_to_an_unsaved_answer_goes_on_its_own_once_it_is_dropped(self):
        """Round 1's finding: the answer's save failed and its wait closed; edit --set then joined the held answer
        ("told right after your answer"). The answer never took: the notice goes on its own, not with it."""
        self.edit(review_records=True, mode="worktree")
        self.crash_before_the_save()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        out = self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=on"])
        self.assertEqual(out["worker_told"], "Its worker is told right after your answer.")
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1, "the notice it took goes on its own")
        self.assertTrue(self.w.got[0].startswith('Your Assistant changed "Sticker book"\'s review settings: Final check is '
                                                 "now on"), self.w.got[0])
        self.assertNotIn("<shepherdr-answer", self.w.got[0])
        self.assertEqual(self.held(), [])

    def test_a_stop_notice_waits_while_its_task_cannot_be_read(self):
        """Round 1's finding: a review settings notice held on its own waits out the person's Stop; with its task list
        unreadable, its Stop can't be read either, so it waits."""
        from shepherdr_task import answer_first
        self.edit(review_records=True, mode="worktree")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["wait"]["outcome"] = t["ask"]["outcome"] = {"how": "moved-on", "at": 2}
            s.dirty = True
        self.w.state = "working"
        self.run_cmd(self.commands.cmd_edit, id=self.ref, set=["final_check=on"])
        self.edit(stopped_by="you")
        with mock.patch.object(answer_first, "_task", lambda key: None):
            self.turn_ends()
        self.assertEqual(self.w.got, [], "no proof the person carried on: it waits")
        self.turn_ends()
        self.assertEqual(self.w.got, [], "still stopped")
        self.edit(stopped_by=None)
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1)
        self.assertIn("Final check is now on", self.w.got[0])

    def test_stop_s_reads_under_the_held_lock_are_bounded(self):
        """Round 1's and 2's findings: after its interrupt, Stop reads its agents' turns with the held list's lock held.
        Each hc read there has a time limit; one that runs out is no answer, and Stop is still saved, that agent's turn
        unknown. Never the turn read before the interrupt: a new turn (4) that began in between and was the one
        interrupted would read, once the grace is over, as the person carrying on, and the held answer would go."""
        self.stop_with_reads(lambda args: None)   # every read runs out of time

    def test_stop_never_takes_a_missing_turn_as_0(self):
        """The final check's finding: hc ls answers (its record has no turn) and then hc get runs out of time, so
        detail() keeps hc ls's record. Its turn is unknown, never 0: idle on turn 4, it would read as carried on."""
        def ls_only(args):
            if args[1] == "ls":
                return {"terminals": [{"address": "t1", "state": "live", "agent": "claude"}]}
            return None   # hc get: runs out of time
        self.stop_with_reads(ls_only)

    def stop_with_reads(self, answer):
        """Holds an answer, then the person's Stop: workers() read turn 3, a new turn 4 began and was the one
        interrupted, and each hc read under the lock gets `answer(args)` (None: it runs out of time). Then the
        scheduler, after the grace, with the agent idle on turn 4, a held pass, the person's reply, a held pass."""
        from shepherdr_task import agents, base
        import shepherdr_task.tick as tick
        limits, real_run = [], base.run
        self.w.state = "working"
        self.answer("Fix 1 and 2.", review_more=True)
        self.assertEqual(len(self.held()), 1, "held: its worker is at work")

        def interrupt(args, **kw):
            self.w.state = "idle"
            return subprocess.CompletedProcess(args, 0, json.dumps({"outcome": "stopped"}), "")

        def stalled(args, **kw):
            if args[0] != "hc":
                return real_run(args, **kw)
            if self.news._held_open:  # under the held list's lock
                limits.append((args[1], kw.get("timeout")))
            if kw.get("timeout") is None:  # a read with no limit would hang here: said as a failed read instead
                return subprocess.CompletedProcess(args, 1, "", "")
            got = answer(args)
            if got is None:
                raise subprocess.TimeoutExpired(args, kw["timeout"])
            return subprocess.CompletedProcess(args, 0, json.dumps(got), "")

        with mock.patch.object(self.commands, "run", interrupt), mock.patch.object(base, "run", stalled), \
                mock.patch.object(self.commands, "live_agents", agents.live_agents), \
                mock.patch.object(self.commands, "detail", agents.detail), \
                mock.patch.object(self.commands, "workers", lambda s, t: [{"address": "t1", "turn": 3}]), \
                mock.patch.object(self.commands, "view", lambda *a, **k: {}):
            self.say(self.commands.cmd_stop, untrusted=False)
        self.assertTrue(limits, "it read the core")
        self.assertEqual({lim for _, lim in limits}, {self.commands.STOP_WAIT_S}, limits)
        t = self.task(self.ref)
        self.assertEqual(t["stopped_by"], "you")
        self.assertNotIn("t1", t["stopped_turns"], "unread in time: unknown, never the turn before the interrupt")

        def tick_with(status, turn):   # the scheduler's Stop pass after the grace, its agent as hc gives it then
            k = {"address": "t1", "state": "live", "agent": "claude", "foreground": {"name": "claude", "pid": 7},
                 "turn": turn, "status": {"state": status}, "labels": {"shepherdr.role": "worker", "shepherdr.task": self.key()}}
            with mock.patch.object(tick, "live_agents", lambda key: [k]), mock.patch.object(tick, "detail", lambda x: x), \
                    mock.patch.object(tick, "store_files", lambda *a: self.store_mod.store_files()), \
                    mock.patch.object(tick, "now", lambda: self.task(self.ref)["stopped_at"] + tick.YOU_GRACE_MS + 1000):
                tick.stopped_pass({})

        tick_with("idle", 4)   # the interrupted turn 4, ended: not the person's
        self.assertEqual(self.task(self.ref).get("stopped_by"), "you", "Stop stays until the person carries on")
        self.turn_ends()
        self.assertEqual(self.w.got, [], "the held answer waits out the Stop")
        tick_with("working", 5)   # the person's next message: it carries on
        self.assertNotIn("stopped_by", self.task(self.ref))
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1)
        self.assertTrue(self.w.got[0].startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Fix 1 and 2.'))

    def held_entries(self):
        with self.news.held_messages() as held:
            return list(held.get("t1") or [])

    def test_seams_591(self):
        """dmalis/shepherdr#591 relies on: the task list written whole when Store.save runs (os.replace), held_messages'
        lock reentrant within a process (Stop holds it across its interrupt and save), and every wait record that
        replaces another building its `prev` in one place (wait_record.prev_of)."""
        import inspect
        from shepherdr_task import durable, news, store, wait_record
        from cmdspace import commands
        # the write moved with dmalis/shepherdr#599: save() commits, commit() hands the whole list to durable.replace,
        # which renames a temp file over it
        self.assertIn("receipt = self.commit()", inspect.getsource(store.Store.save))
        self.assertIn('durable.replace(self.path, text + "\\n", self.top())', inspect.getsource(store.Store.commit))
        self.assertIn("os.replace(tmp, path)", inspect.getsource(durable.replace))
        self.assertIn("if _held_open:", inspect.getsource(news.held_messages))
        src = inspect.getsource(commands.cmd_stop)
        lock = "with held_messages(), hc_bounded(STOP_WAIT_S):"
        self.assertIn(lock, src)
        self.assertLess(src.index(lock), src.index('"hc", "interrupt"'))
        self.assertLess(src.index('"hc", "interrupt"'), src.index("s.save()"))
        self.assertEqual(inspect.getsource(wait_record).count('"prev": prev_of(w'), 3)

    # ---- seams this relies on --------------------------------------------------------------------------------------

    def test_seams(self):
        """dmalis/shepherdr#580 relies on: the wait's words naming the one-command forms, review-more's round in one
        place (commands.add_round), and the held list's one message per agent and kind."""
        import inspect
        from shepherdr_task import news, review_decide
        from cmdspace import commands
        src = inspect.getsource(review_decide.wait)
        for form in ("--review-more", "--final-check off", "--follow-up"):
            self.assertIn(form, src)
        self.assertIn("add_round(s, t, labels", inspect.getsource(commands.cmd_review_more))
        self.assertIn('"\\n\\n".join(x["text"] for x in batch)', inspect.getsource(news.held_pass))


if __name__ == "__main__":
    unittest.main()
