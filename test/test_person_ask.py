"""Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756; shepherdr_task/person_ask.py):
the Assistant's own question, `shepherdr-task alert "<q>" --ask`, a card under Needs you that returns at once; the
person's answer, `ask-answer`, as one news line to that Assistant; an Accept card's tap as the person's own Accept.

On Scheduled's real task list on disk (test_shepherdr_task.py); hc, the caller's labels and delivery are faked. The
card itself: web/shared/person-asks.test.ts."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

import test_shepherdr_task as H  # noqa: E402  (Scheduled's throwaway task list)

ASSISTANT = {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}


class PersonAsks(unittest.TestCase):
    run_cmd, add, task = H.Scheduled.run_cmd, H.Scheduled.add, H.Scheduled.task

    def setUp(self):
        H.Scheduled.setUp(self)
        import shepherdr_task.person_ask as pa
        import shepherdr_task.news as news
        import shepherdr_task.launch as launch
        self.pa = pa
        import shepherdr_task.held_marks as held_marks
        self.me, self.held, self.passed = dict(ASSISTANT), [], []
        # the held queue's delivery marks, faked: held on hold, sent by held_pass while self.resting, else still held
        self.marks, self.resting, self.coordinator = {}, True, "t5"

        def hold(addr, text, how="send", mark=None, **kw):
            self.held.append((addr, text, how))
            self.marks[mark] = ("held", addr)

        def held_pass(report, only=None):
            self.passed.append(only)
            for m, (st, addr) in list(self.marks.items()):
                if st == "held" and self.resting and (only is None or addr in only):
                    self.marks[m] = ("sent", addr)
        patches = [mock.patch.object(pa, "caller", lambda: self.me),
                   mock.patch.object(launch, "coordinator_in", lambda space: self.coordinator if space == "sp1" else None),
                   mock.patch.object(news, "hold", hold),
                   mock.patch.object(news, "held_pass", held_pass),
                   mock.patch.object(held_marks, "state", lambda ms: {m: self.marks.get(m, ("lost",))[0] for m in ms}),
                   # never a real agent's terminal: the person's own shell unless a test says otherwise
                   mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "", "HC_TERMINAL_SOCKET": ""})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("HC_TERMINAL_SOCKET", None)

    def asked(self, q="Ship the dark theme first?", **kw):
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t5"}):
            return self.run_cmd(self.commands.cmd_alert, title=q, ask=kw.pop("ask", ""), body=kw.pop("body", None),
                                task=kw.pop("task", None), wait=None, choice=kw.pop("choice", None),
                                settled=kw.pop("settled", False), accept=kw.pop("accept", None), **kw)

    def answered(self, ask, text="", accept=False, **kw):
        if accept:   # as the card sends it: the revision and task it shows
            x = next((x for x in self.asks() if x["id"] == ask), None) or {}
            kw.setdefault("rev", self.pa.rev_of(x) if x else 1)
            kw.setdefault("accept_task", (x.get("accept") or {}).get("ref") or "SD-1")
        return self.run_cmd(self.pa.cmd_ask_answer, ask_id=ask, text=text, accept=accept, **kw)

    def asks(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return [dict(x) for x in s.data.get("person_asks") or []]

    def refused(self, fn, *words, **kw):
        with self.assertRaises(self.Fail) as e:
            fn(**kw)
        for w in words:
            self.assertIn(w, str(e.exception))

    def test_an_ask_is_a_card_and_the_command_returns_at_once(self):
        out = self.asked(choice=["Yes, dark first", "Both at once", "Yes, dark first"], body="Light is nearly done.")
        self.assertRegex(out["ask"], r"^[0-9a-f]{12}$")
        self.assertFalse(out["again"])
        [x] = self.asks()
        self.assertEqual((x["id"], x["q"], x["why"], x["choices"], x["space"], x["by"]),
                         (out["ask"], "Ship the dark theme first?", "Light is nearly done.", ["Yes, dark first", "Both at once"],
                          "sp1", "t5"))
        self.assertTrue(self.pa.is_open(x))
        # it holds nothing: no message to anyone, nothing waits on the person's answer
        self.assertEqual((self.held, self.passed), ([], []))
        text = self.io.StringIO()
        with self.redirect(text), mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t5"}):
            self.commands.cmd_alert(self.argparse.Namespace(title="Another one?", ask="", body=None, task=None, wait=None,
                                                            choice=None, settled=False, accept=None, folder=self.folder,
                                                            json=False))
        self.assertIn("This returns now: carry on with your tasks.", text.getvalue())
        self.assertIn('<shepherdr-news event="answer" ask="', text.getvalue())

    def test_only_a_spaces_assistant_asks(self):
        self.refused(self.asked, "Say the question", q="  ")
        self.refused(self.asked, "use one or the other", task=["1"])
        for me in ({"shepherdr.role": "worker", "shepherdr.task": "x#1"}, {"shepherdr.role": "reviewer"}, {}):
            self.me = me
            self.refused(self.asked, "Only a space's Assistant asks the person this way")
        self.me = {"shepherdr.role": "coordinator"}
        self.refused(self.asked, "which space")
        self.assertEqual(self.asks(), [])

    def test_a_re_ask_keeps_one_card(self):
        first = self.asked(choice=["Yes", "No"])["ask"]
        again = self.asked("ship the dark theme  FIRST?", choice=["Yes, today", "No"])
        self.assertEqual((again["ask"], again["again"]), (first, True))
        [x] = self.asks()
        self.assertEqual((x["q"], x["choices"]), ("ship the dark theme FIRST?", ["Yes, today", "No"]))
        # by its id, with new words: still the same card
        self.asked("Dark theme first, or both together?", ask=first)
        self.assertEqual([(x["id"], x["q"]) for x in self.asks()], [(first, "Dark theme first, or both together?")])
        # another question is another card; an id that isn't open asks nothing
        other = self.asked("Rename the project?")["ask"]
        self.assertNotEqual(other, first)
        self.assertEqual(len(self.asks()), 2)
        self.refused(self.asked, "isn't open in this space", ask="0" * 12)
        # another space's Assistant asking the same words gets its own card
        self.me = {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp2"}
        self.assertNotEqual(self.asked("Rename the project?")["ask"], other)
        self.assertEqual(len(self.asks()), 3)

    def test_withdrawing_removes_the_card(self):
        a = self.asked()["ask"]
        self.refused(self.asked, "Name the ask you withdraw", q="", settled=True)
        self.me = {"shepherdr.role": "coordinator", "shepherdr.space": "sp2"}
        self.refused(self.asked, "isn't in this space", q="", ask=a, settled=True)
        self.me = dict(ASSISTANT)
        out = self.asked(q="", ask=a, settled=True)
        self.assertEqual(out, {"ask": a, "withdrawn": True})
        [x] = self.asks()
        self.assertFalse(self.pa.is_open(x))
        self.assertEqual(self.asked(q="", ask=a, settled=True)["withdrawn"], False)
        self.refused(self.answered, "withdrawn already", ask=a, text="Yes")
        self.assertEqual(self.held, [])

    def test_the_answer_arrives_as_one_news_line_to_that_assistant(self):
        a = self.asked(choice=["Yes, dark first", "Both at once"])["ask"]
        out = self.answered(a, "Both <at> once")
        self.assertEqual((out["ask"], out["how"], out["to"]), (a, "words", "t5"))
        self.assertEqual(self.held, [("t5", f'<shepherdr-news event="answer" ask="{a}">The person answered your question '
                                            f'“Ship the dark theme first?”: Both ‹at› once</shepherdr-news>', "news")])
        self.assertEqual(self.passed, [{"t5"}])
        [x] = self.asks()
        self.assertEqual((x["answered"]["text"], x["answered"]["how"]), ("Both <at> once", "words"))
        # once: a second tap sends nothing again
        self.refused(self.answered, "answered already", ask=a, text="Yes")
        self.assertEqual(len(self.held), 1)
        self.refused(self.answered, "isn't here any more", ask="0" * 12, text="Yes")
        b = self.asked("Rename it?")["ask"]
        self.refused(self.answered, "not both", ask=b)
        self.refused(self.answered, "has no Accept", ask=b, accept=True)

    def test_an_answer_never_comes_from_an_agents_terminal(self):
        a = self.asked()["ask"]
        for env in ({"HC_TERMINAL_ID": "t5"}, {"HC_TERMINAL_SOCKET": "/x/sock"}):
            with mock.patch.dict(os.environ, env):
                self.refused(self.answered, "never from an agent's terminal", ask=a, text="Yes")
        self.assertEqual(self.held, [])
        self.assertTrue(self.pa.is_open(self.asks()[0]))

    def test_an_accept_card_merges_only_as_the_persons_own_accept(self):
        ref = self.add("Dark theme", here=True)["ref"]
        self.refused(self.asked, "isn't Ready", q="Accept Dark theme?", accept=ref)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="ready")
            s.dirty = True
        a = self.asked("Accept Dark theme?", accept=ref)
        self.assertEqual(a["accept"], ref)
        self.assertEqual(self.asks()[0]["accept"]["name"], "Dark theme")
        # from an agent's terminal: refused before anything is accepted
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t5"}):
            self.refused(self.answered, "never from an agent's terminal", ask=a["ask"], accept=True)
        self.assertEqual(self.task(ref)["state"], "ready")
        # the person's tap: the task's own Accept, theirs
        out = self.answered(a["ask"], accept=True)
        t = self.task(ref)
        self.assertEqual((t["state"], t["merge_by"]), ("done", "person"))
        self.assertEqual(out["how"], "accept")
        [(to, line, how)] = self.held
        self.assertEqual(to, "t5")
        self.assertIn("The person tapped Accept on your question “Accept Dark theme?”", line)
        self.assertEqual(self.asks()[0]["answered"]["how"], "accept")

    def test_a_failed_accept_leaves_the_question_open(self):
        ref = self.add("Dark theme", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="ready")
            s.dirty = True
        a = self.asked("Accept Dark theme?", accept=ref)["ask"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="running")
            s.dirty = True
        self.refused(self.answered, "Not accepted", "isn't ready", ask=a, accept=True)
        self.assertTrue(self.pa.is_open(self.asks()[0]))
        self.assertEqual(self.held, [])

    def test_closed_asks_go_after_a_day(self):
        a = self.asked()["ask"]
        self.answered(a, "Yes")
        later = self.pa.now() + self.pa.KEEP_MS + 1
        with mock.patch.object(self.pa, "now", lambda: later):
            self.asked("Next one?")
        self.assertEqual([x["q"] for x in self.asks()], ["Next one?"])

    def cli(self, *argv, env=None):
        """shepherdr-task's own entry, as a shell or the app runs it; a job or another machine fails the test."""
        import shepherdr_task.cli as cli
        import shepherdr_task.link as link
        ran, done = [], mock.Mock(returncode=0, stdout="", stderr="")
        err = self.io.StringIO()
        with mock.patch.object(sys, "argv", ["shepherdr-task", *argv]), mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(link, "local_action", lambda *a, **k: ran.append(("job", a)) or done), \
                mock.patch.object(cli, "remote", lambda *a, **k: ran.append(("on", a)) or 0), \
                mock.patch.object(cli, "remote_run", lambda *a, **k: ran.append(("on", a))), \
                mock.patch.object(sys, "stderr", err), self.redirect(self.io.StringIO()):
            code = cli.main()
        return code, ran, err.getvalue()

    def test_an_agent_cant_answer_by_a_job_or_another_machine(self):
        # review of #756: the command's own check can't see the terminal once it runs as a job (--detach) or on
        # another machine (--on): refused before it goes anywhere, whichever way it is sent
        ref = self.add("Dark theme", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="ready")
            s.dirty = True
        a = self.asked("Accept Dark theme?", accept=ref)["ask"]
        for lead in (["--detach"], ["--on", "mini"], []):
            code, ran, err = self.cli(*lead, "ask-answer", a, "--accept", "--folder", self.folder, env={"HC_TERMINAL_ID": "t5"})
            self.assertEqual((code, ran), (1, []), lead)
            self.assertIn("never from an agent's terminal", err)
        self.assertEqual(self.task(ref)["state"], "ready")
        self.assertTrue(self.pa.is_open(self.asks()[0]))
        # the person's own shell: answered
        code, ran, _ = self.cli("ask-answer", a, "--text=Later", "--folder", self.folder)
        self.assertEqual((code, ran), (0, []))
        self.assertEqual(self.asks()[0]["answered"]["text"], "Later")

    def test_words_that_look_like_a_flag_stay_words(self):
        # review of #756: the app sends the words as --text=<words>, so a reply "--accept" is never an Accept
        ref = self.add("Dark theme", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="ready")
            s.dirty = True
        a = self.asked("Accept Dark theme?", accept=ref)["ask"]
        code, _, _ = self.cli("ask-answer", a, "--text=--accept", "--folder", self.folder)
        self.assertEqual(code, 0)
        self.assertEqual(self.task(ref)["state"], "ready")
        x = self.asks()[0]["answered"]
        self.assertEqual((x["how"], x["text"]), ("words", "--accept"))

    def test_a_card_asked_again_since_is_read_again(self):
        # review of #756: a tap on the card as it showed binds to its revision, and an Accept to its task
        one = self.add("Dark theme", here=True)["ref"]
        two = self.add("Light theme", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            for r in (one, two):
                s.find(r).update(state="ready")
            s.dirty = True
        a = self.asked("Accept this one?", accept=one)["ask"]
        shown = self.pa.rev_of(self.asks()[0])
        with mock.patch.object(self.pa, "now", lambda: shown + 5):
            self.asked("Accept this one?", ask=a, accept=two)   # asked again: now for the other task
        self.refused(lambda **kw: self.run_cmd(self.pa.cmd_ask_answer, ask_id=a, text="", accept=True, rev=shown,
                                               accept_task=one, **kw), "card changed", "asked again", "Read it again")
        self.refused(lambda **kw: self.run_cmd(self.pa.cmd_ask_answer, ask_id=a, text="", accept=True,
                                               rev=self.pa.rev_of(self.asks()[0]), accept_task=one, **kw),
                     "card changed", "not the task it showed")
        self.assertEqual((self.task(one)["state"], self.task(two)["state"]), ("ready", "ready"))
        self.assertTrue(self.pa.is_open(self.asks()[0]))
        # the card as it shows now: accepted
        self.run_cmd(self.pa.cmd_ask_answer, ask_id=a, text="", accept=True, rev=self.pa.rev_of(self.asks()[0]),
                     accept_task=two)
        self.assertEqual((self.task(one)["state"], self.task(two)["state"]), ("ready", "done"))

    def test_an_accept_carries_the_vision_pair_the_card_showed(self):
        # review of #756: a vision-held task accepts only with the pair its card shows, as its own card sends it
        ref = self.add("Dark theme", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="ready")
            s.dirty = True
        a = self.asked("Accept Dark theme?", accept=ref)["ask"]
        got = []
        import shepherdr_task.commands as commands
        real = commands.cmd_accept
        with mock.patch.object(commands, "cmd_accept", lambda args: got.append((args.head, args.base, args.by_agent)) or real(args)):
            self.answered(a, accept=True, head="a" * 40, base="b" * 40)
        self.assertEqual(got, [("a" * 40, "b" * 40, False)])

    def test_an_answer_is_kept_until_an_assistant_runs(self):
        # review of #756: with no Assistant running in the space (or the hold failing), the answer is kept untold and
        # the news pass hands it over once one runs; never sent to the terminal that asked, gone by then
        import shepherdr_task.launch as launch
        a = self.asked()["ask"]
        with mock.patch.object(launch, "coordinator_in", lambda space: None):
            out = self.answered(a, "Ship it")
        self.assertIsNone(out["to"])
        self.assertEqual(self.held, [])
        [x] = self.asks()
        self.assertTrue(self.pa.untold(x))
        self.assertFalse(self.pa.is_open(x))
        # kept past a day while untold
        later = self.pa.now() + self.pa.KEEP_MS + 1
        with mock.patch.object(self.pa, "now", lambda: later):
            self.asked("Next one?")
        self.assertIn(a, [x["id"] for x in self.asks()])
        # the hold failing keeps it untold too
        import shepherdr_task.news as news

        def boom(*a, **k):
            raise OSError("disk full")
        with mock.patch.object(news, "hold", boom), self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.pa.tell_pass(s)
        self.assertTrue(self.pa.untold(next(x for x in self.asks() if x["id"] == a)))
        # the news pass reads the list to write because of it, and hands it over to the running Assistant, once
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertTrue(self.pa.any_untold(s.data))
        self.news_pass()
        self.news_pass()
        self.assertEqual(len(self.held), 1)
        self.assertEqual(self.held[0][0], "t5")
        self.assertIn("Ship it", self.held[0][1])
        self.assertFalse(self.pa.untold(next(x for x in self.asks() if x["id"] == a)))
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertFalse(self.pa.any_untold(s.data))

    def news_pass(self):
        """news.news_pass's order: tell_pass under the list's write lock, then held_pass."""
        news = sys.modules["shepherdr_task.news"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.pa.tell_pass(s)
        news.held_pass({})

    def ready_accept(self, q="Accept Dark theme?"):
        ref = self.add("Dark theme", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="ready")
            s.dirty = True
        return ref, self.asked(q, accept=ref)["ask"]

    def test_an_accept_needs_the_cards_revision_and_task(self):
        # Shepherdr's targeted fix for #756: no longer optional; without either nothing runs
        ref, a = self.ready_accept()
        rev = self.pa.rev_of(self.asks()[0])
        for kw in ({"accept_task": ref}, {"rev": rev}, {}):
            self.refused(lambda **k: self.run_cmd(self.pa.cmd_ask_answer, ask_id=a, text="", accept=True, **kw, **k),
                         "--rev, --task", "Nothing was accepted")
        self.assertEqual(self.task(ref)["state"], "ready")
        self.assertTrue(self.pa.is_open(self.asks()[0]))

    def test_an_accept_is_claimed_before_it_runs(self):
        # Shepherdr's targeted fix for #756: checked and claimed under one lock; a re-ask, a withdraw or a second tap
        # while it runs is refused, and a re-ask before the tap makes the old tap say the card changed
        ref, a = self.ready_accept()
        shown = self.pa.rev_of(self.asks()[0])
        with mock.patch.object(self.pa, "now", lambda: shown + 5):
            self.asked("Accept Dark theme? It has the fix now.", ask=a, accept=ref)
        ran = []
        with mock.patch.object(self.pa, "accept_now", lambda args, r: ran.append(r) or {}):
            self.refused(self.answered, "card changed", "Read it again", ask=a, accept=True, rev=shown)
        self.assertEqual(ran, [])
        # mid-Accept: the card is held still
        seen = {}

        def accept_now(args, r):
            [x] = self.asks()
            seen["claim"] = x.get("accepting")
            for fn, kw in ((self.asked, {"q": "Accept it now?", "ask": a, "accept": ref}),
                           (self.asked, {"q": "", "ask": a, "settled": True}),
                           (self.answered, {"ask": a, "accept": True})):
                with self.assertRaises(self.Fail) as e:
                    fn(**kw)
                seen.setdefault("refusals", []).append(str(e.exception))
            return {"accepted": "abc1234"}
        with mock.patch.object(self.pa, "accept_now", accept_now):
            out = self.answered(a, accept=True)
        self.assertEqual((seen["claim"]["rev"], seen["claim"]["task"]), (self.pa.rev_of(self.asks()[0]), ref))
        self.assertEqual(len(seen["refusals"]), 3)
        self.assertIn("Nothing was asked", seen["refusals"][0])
        self.assertIn("Nothing was withdrawn", seen["refusals"][1])
        self.assertIn("Accept is running already", seen["refusals"][2])
        [x] = self.asks()
        self.assertNotIn("accepting", x)
        self.assertEqual((out["how"], x["answered"]["how"]), ("accept", "accept"))
        self.assertEqual(x["q"], "Accept Dark theme? It has the fix now.")

    def test_a_failed_accept_gives_its_claim_back(self):
        ref, a = self.ready_accept()

        def boom(args, r):
            raise self.Fail("Not accepted: its checks failed. The question stays open.")
        with mock.patch.object(self.pa, "accept_now", boom):
            self.refused(self.answered, "Not accepted", ask=a, accept=True)
        [x] = self.asks()
        self.assertNotIn("accepting", x)
        self.assertTrue(self.pa.is_open(x))
        self.asked("Accept Dark theme? Fixed.", ask=a, accept=ref)   # asked again: allowed
        # a claim left by a crash lapses
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["person_asks"][0]["accepting"] = {"at": self.pa.now() - self.pa.CLAIM_MS - 1}
            s.dirty = True
        self.asked("Accept Dark theme? Fixed again.", ask=a, accept=ref)

    def test_an_answer_stays_pending_until_its_delivery_is_confirmed(self):
        # Shepherdr's targeted fix for #756: held for a busy Assistant is not delivered; the card keeps it pending
        a = self.asked()["ask"]
        self.resting = False   # the Assistant is mid-turn: the hold waits
        out = self.answered(a, "Ship it")
        self.assertEqual((out["to"], out["told"]), ("t5", False))
        self.assertTrue(self.pa.untold(self.asks()[0]))
        # its next passes: still on its way, never held a second time
        self.news_pass()
        self.news_pass()
        self.assertEqual(len(self.held), 1)
        self.assertTrue(self.pa.untold(self.asks()[0]))
        # its turn ends: the pass after its line went confirms it
        self.resting = True
        self.news_pass()   # sent now
        self.assertTrue(self.pa.untold(self.asks()[0]))
        self.news_pass()   # confirmed
        self.assertFalse(self.pa.untold(self.asks()[0]))
        self.assertEqual(len(self.held), 1)

    def test_an_answer_lost_with_its_terminal_goes_to_the_spaces_assistant_now(self):
        # Shepherdr's targeted fix for #756: the terminal that would get it ended before it went (the held queue drops
        # it): sent again, to the space's Assistant running now
        a = self.asked()["ask"]
        self.resting = False
        self.answered(a, "Ship it")
        [(m, _)] = self.marks.items()
        self.marks[m] = ("lost", "t5")       # t5 ended: its held line dropped, never sent
        self.coordinator = "t9"              # a new Assistant runs in the space
        self.resting = True
        self.news_pass()
        self.assertEqual([to for to, _, _ in self.held], ["t5", "t9"])
        self.assertIn("Ship it", self.held[1][1])
        self.news_pass()
        self.assertFalse(self.pa.untold(self.asks()[0]))
        self.assertEqual(len(self.held), 2)
        # lost with no Assistant running there: kept pending, its card still shows it
        b = self.asked("Next one?")["ask"]
        self.resting = False
        self.answered(b, "Later")
        m = [k for k in self.marks if f":{b}:" in k][0]
        self.marks[m] = ("lost", "t9")
        self.coordinator = None
        self.news_pass()
        x = next(x for x in self.asks() if x["id"] == b)
        self.assertTrue(self.pa.untold(x))
        self.assertNotIn("queued", x["answered"])
        self.assertEqual(len(self.held), 3)   # held once when answered, for t9; never again

    def test_a_failing_hand_over_says_retrying_never_stopped(self):
        # Shepherdr's targeted fix for #756: the Assistant runs but its hold fails: "not delivered yet, retrying"
        import shepherdr_task.news as news
        a = self.asked()["ask"]

        def boom(*a, **k):
            raise OSError("disk full")
        with mock.patch.object(news, "hold", boom):
            out = self.answered(a, "Ship it")
        self.assertEqual((out["to"], out["retrying"]), (None, True))
        [x] = self.asks()
        self.assertTrue(x["answered"]["retrying"])
        self.assertTrue(self.pa.untold(x))
        self.news_pass()   # the hold works again: on its way, no longer retrying
        x = self.asks()[0]
        self.assertNotIn("retrying", x["answered"])
        self.assertEqual(x["answered"]["queued"]["to"], "t5")
        self.news_pass()
        self.assertFalse(self.pa.untold(self.asks()[0]))
        # no Assistant there at all: kept, and said so (not retrying)
        b = self.asked("Next one?")["ask"]
        self.coordinator = None
        out = self.answered(b, "Later")
        self.assertEqual((out["to"], out["retrying"]), (None, False))

    def test_the_cli_and_the_news_pass_hold_an_answer_once(self):
        # Shepherdr's targeted fix for #756: ask-answer and the scheduler share one claim, under the list's lock
        a = self.asked()["ask"]
        self.resting = False
        import shepherdr_task.news as news
        real = news.held_pass

        def pass_between(report, only=None):   # the scheduler's pass runs between ask-answer's save and its confirm
            with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
                self.pa.tell_pass(s)
            real(report, only)
        with mock.patch.object(news, "held_pass", pass_between):
            self.answered(a, "Ship it")
        self.assertEqual(len(self.held), 1)
        # a list saved before its hold was recorded (a lost save): the mark is the answer's own, so no second hold
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["person_asks"][0]["answered"].pop("queued")
            s.dirty = True
        self.news_pass()
        self.assertEqual(len(self.held), 1)

    def test_switched_off_nothing_is_asked(self):
        # review of #756: with the plugin off no card shows, so the Assistant is told to use its question tool
        path = os.path.join(self.folder, "settings-off.json")
        with open(path, "w") as f:
            json.dump({"everywhere": {"plugins_off": ["person-asks"]}}, f)
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path}):
            self.refused(self.asked, "question cards are off", "question tool")
        self.assertEqual(self.asks(), [])

    def test_the_news_pass_hands_over_kept_answers(self):
        """dmalis/shepherdr#756 pins news_pass's hook: a list with an untold answer is read to write, and tell_pass runs."""
        import inspect
        import shepherdr_task.news as news
        src = inspect.getsource(news.news_pass)
        self.assertIn("person_ask.any_untold(d)", src)
        self.assertIn("person_ask.tell_pass(s)", src)
        self.assertIn("held_pass(report)", src)

    def test_the_seams_it_relies_on(self):
        """dmalis/shepherdr#756 pins upstream's names it calls: an alert hook, the person's Accept, the news hold."""
        import inspect
        import shepherdr_task.cli as cli
        import shepherdr_task.link as link
        import shepherdr_task.news as news
        import shepherdr_task.vision_hold as vision_hold
        self.assertIn("cmd_ask_person", inspect.getsource(self.commands.cmd_alert))
        self.assertIn("vision_hold.by_person(args)", inspect.getsource(self.commands.cmd_accept))
        self.assertIn('getattr(args, "by_agent", False)', inspect.getsource(vision_hold.by_person))
        self.assertIn('\ndef hold(address, text, how="send"', inspect.getsource(news))
        self.assertIn("\ndef held_pass(report, only=None", inspect.getsource(news))
        self.assertIn("ask-answer", link.ACTIONS)  # the person's tap on another machine's card runs there whole
        src = inspect.getsource(cli.main)
        for words in ('"--ask", nargs="?", const=""', '"--accept", metavar="TASK"', 'cmd("ask-answer", cmd_ask_answer'):
            self.assertIn(words, src)


if __name__ == "__main__":
    unittest.main()
