"""Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756; shepherdr_task/person_ask.py):
the Assistant's own question, `shepherdr-task alert "<q>" --ask`, a card under Needs you that returns at once; the
person's answer, `ask-answer`, as one news line to that Assistant, held once and never recorded as delivered before it
went. A card may offer a Ready task's Accept, bound to the task's record as the card showed it (layer 10d part 6).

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

import test_task_schedules  # noqa: E402

ASSISTANT = {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}


class PersonAsks(unittest.TestCase):
    run_cmd, add, task = test_task_schedules.Scheduled.run_cmd, test_task_schedules.Scheduled.add, test_task_schedules.Scheduled.task

    def setUp(self):
        test_task_schedules.Scheduled.setUp(self)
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
                                settled=kw.pop("settled", False), **kw)

    def answered(self, ask, text="", **kw):
        return self.run_cmd(self.pa.cmd_ask_answer, ask_id=ask, text=text, **kw)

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
                                                            choice=None, settled=False, folder=self.folder,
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

    def test_a_card_that_tells_a_tasks_review_as_passed_is_never_asked(self):
        """dmalis/shepherdr#775: the e2e run's card said "passed it with no findings" and offered "Land on Claude's
        review" for a task whose only reviewer ended without a verdict. A card naming that task by its title is refused;
        told as recorded, it is asked."""
        from shepherdr_task.base import now
        ref = self.add("Sticker book", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="running", started=1, review_reviewer={"agent": "claude"}, review_launches=[
                {"id": "rv-1", "agent": "claude", "state": "failed", "why": "no answer", "at": now()}])
            s.dirty = True
        self.refused(self.asked, "it says Claude Code passed or found nothing", "Claude Code ended without a verdict",
                     "Nothing was asked.", q="Sticker book: Claude passed it with no findings. Land it?")
        self.refused(self.asked, "names a review that didn't pass", q="Land Sticker book?",
                     choice=["Land on Claude's review", "Hold it"])
        self.assertEqual(self.asks(), [])
        # named by its key instead of its title: the same check (the review found the key let it through)
        self.refused(self.asked, "it says Claude Code passed or found nothing", "Nothing was asked.",
                     q=f"{ref}: Claude Code: passed with no findings. Land it?")
        self.refused(self.asked, "names a review that didn't pass", q=f"Land {ref.lower()}?",
                     choice=["Land on Claude's verdict", "Hold it"])
        self.asked("Sticker book wasn't reviewed (Claude Code ended without a verdict). Merge it unreviewed?",
                   choice=["Merge unreviewed", "Try Claude's review again"])
        self.assertEqual(len(self.asks()), 1)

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
        self.refused(self.answered, "Give the answer's words", ask=b)

    def ready(self, title):
        ref = self.add(title, here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="ready")
            s.dirty = True
        return ref

    def test_a_card_offers_a_tasks_accept_bound_to_what_it_showed(self):
        """Layer 10d part 6 (Feedback ba8f231713): an Assistant's card that asks to Accept a task offers it in one tap
        again. Shepherdr's hold on #756 still holds: a stale card never accepts another task or another commit. The
        card keeps the task's approval record as it showed it; a newer hand-in since, or the card asked again since,
        is refused with nothing accepted and the card kept."""
        ref, other = self.ready("Dark theme"), self.ready("Light theme")
        self.edit_task(ref, head="a" * 40)
        self.refused(self.asked, "isn't Ready", "Nothing was asked.", q="Merge Sticker book?",
                     accept_task=self.add("Sticker book", here=True)["ref"])
        out = self.asked("Merge Dark theme?", accept_task=ref)
        a = out["ask"]
        self.assertEqual((out["accepts"]["task"], out["accepts"]["title"], out["accepts"]["commit"]), (ref, "Dark theme", "a" * 40))
        shown = self.pa.rev_of(self.asks()[0])
        # a newer hand-in since the card asked: refused, nothing accepted, the card still open
        self.edit_task(ref, head="b" * 40)
        self.refused(self.answered, "it is commit bbbbbbb", "nothing accepted", ask=a, accept=True, rev=shown)
        self.assertEqual((self.task(ref)["state"], self.pa.is_open(self.asks()[0]), self.held), ("ready", True, []))
        # asked again: the card shows the hand-in now; a tap on the card as it showed before is read again
        self.asked("Merge Dark theme?", accept_task=ref)
        self.refused(self.answered, "changed since you saw it", "Nothing was accepted.", ask=a, accept=True, rev=shown)
        out = self.answered(a, accept=True, rev=self.pa.rev_of(self.asks()[0]))
        self.assertEqual((out["how"], out["answer"]), ("accept", "Accept “Dark theme”"))
        self.assertEqual((self.task(ref)["state"], self.task(other)["state"]), ("done", "ready"))
        self.assertIn("The person answered your question “Merge Dark theme?”: Accept “Dark theme”", self.held[0][1])
        self.refused(self.answered, "answered already", ask=a, accept=True, rev=self.pa.rev_of(self.asks()[0]))
        # a card that offers no Accept takes only words; asked again without --accept, it offers none
        b = self.asked("Merge Light theme?", accept_task=other)["ask"]
        self.asked("Merge Light theme?")
        x = next(x for x in self.asks() if x["id"] == b)
        self.assertNotIn("accepts", x)
        self.refused(self.answered, "doesn't offer a task's Accept", ask=b, accept=True, rev=self.pa.rev_of(x))
        self.assertEqual(self.task(other)["state"], "ready")
        self.refused(self.asked, "can't offer a task's Accept too", q="Merge Light theme?", accept_task=other,
                     setting="review_rounds=2")

    def test_an_accept_choice_without_the_tasks_accept_is_never_offered(self):
        """dmalis/shepherdr#1173 (item 7): the person tapped "Accept it" on an Assistant's card whose choices were only
        words, and nothing merged. A choice that reads as an Accept is offered only as the task's own
        one-tap Accept (--accept <task>), which merges as accept does; plain words that say it are refused, nothing
        asked."""
        ref = self.ready("Dark theme")
        self.edit_task(ref, head="a" * 40)
        for choice in (["Accept it", "Hold it"], ["Hold it", "accept now"], ["Accept “Dark theme”"]):
            with self.subTest(choice=choice):
                self.refused(self.asked, "--accept", "Nothing was asked.", q="Land Dark theme?", choice=choice)
        self.assertEqual(self.asks(), [])
        out = self.asked("Land Dark theme?", accept_task=ref, choice=["Hold it"])
        self.assertEqual(out["accepts"]["task"], ref, "the card's own Accept, beside the words")
        self.asked("Ship the dark theme first?", choice=["Yes, dark first", "Accepting light later is fine"])   # not an Accept

    def test_a_re_ask_never_overtakes_an_accept_under_way(self):
        """Part 6's review, its first blocker: the card asked again to offer another task while its tap's Accept runs.
        The card is claimed before the Accept starts, so the re-ask is refused and only the task it showed is
        accepted; the card is answered with that Accept."""
        ref, other = self.ready("Dark theme"), self.ready("Light theme")
        a = self.asked("Merge Dark theme?", accept_task=ref)["ask"]
        import shepherdr_task.merge_gate as mg
        real, tried = mg.cmd_accept, []

        def racing(ns):
            with self.assertRaises(self.Fail) as e:
                self.asked("Merge Light theme?", ask=a, accept_task=other)
            tried.append(str(e.exception))
            with self.assertRaises(self.Fail):
                self.asked(q="", ask=a, settled=True)   # nor withdrawn
            return real(ns)
        with mock.patch.object(mg, "cmd_accept", racing):
            out = self.answered(a, accept=True, rev=self.pa.rev_of(self.asks()[0]))
        self.assertIn("being set now", tried[0])
        self.assertEqual((out["answer"], self.task(ref)["state"], self.task(other)["state"]),
                         ("Accept “Dark theme”", "done", "ready"))
        x = self.asks()[0]
        self.assertEqual((x["accepts"]["task"], "claim" in x, "accepting" in x), (ref, False, False))

    def test_an_accept_whose_answer_died_still_reaches_its_assistant(self):
        """Part 6's review, its second blocker: the task's Accept went through and the tap died before the answer was
        saved. The card's intent, saved first, lets the news pass close the card as that Accept and tell its Assistant
        once the dead tap's claim runs out, and a tap again only answers it, never accepting twice."""
        ref = self.ready("Dark theme")
        a = self.asked("Merge Dark theme?", accept_task=ref)["ask"]
        rev = self.pa.rev_of(self.asks()[0])
        with mock.patch.object(self.pa, "_answered", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.answered(a, accept=True, rev=rev)
        self.assertEqual((self.task(ref)["state"], self.pa.is_open(self.asks()[0]), self.held), ("done", True, []))
        # while its claim holds, a tap again waits; the news pass leaves it to the tap
        self.refused(self.answered, "being set now", ask=a, accept=True, rev=rev)
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertTrue(self.pa.any_untold(s.data), "the news pass reads a card whose Accept is under way")
        later = self.pa.now() + self.pa.CLAIM_MS + 1
        import shepherdr_task.merge_gate as mg
        with mock.patch.object(self.pa, "now", lambda: later), \
                mock.patch.object(mg, "cmd_accept", side_effect=AssertionError("accepted twice")):
            # a tap again once the claim ran out: answered, its Assistant told, the task not accepted again
            out = self.answered(a, accept=True, rev=rev)
        self.assertEqual((out["answer"], self.pa.is_open(self.asks()[0])), ("Accept “Dark theme”", False))
        self.assertIn("Accept “Dark theme”", self.held[0][1])

    def test_a_died_accept_is_closed_by_the_news_pass(self):
        """the same death with no tap again: the news pass closes the card as its Accept, told once; an Accept that
        never went through (it died before) only drops its intent, the card offered as before"""
        ref, other = self.ready("Dark theme"), self.ready("Light theme")
        a = self.asked("Merge Dark theme?", accept_task=ref)["ask"]
        b = self.asked("Merge Light theme?", accept_task=other)["ask"]
        import shepherdr_task.merge_gate as mg
        with mock.patch.object(self.pa, "_answered", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.answered(a, accept=True, rev=self.pa.rev_of(next(x for x in self.asks() if x["id"] == a)))
        with mock.patch.object(mg, "cmd_accept", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.answered(b, accept=True, rev=self.pa.rev_of(next(x for x in self.asks() if x["id"] == b)))
        later = self.pa.now() + self.pa.CLAIM_MS + 1
        with mock.patch.object(self.pa, "now", lambda: later), self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.pa.tell_pass(s)
        xa, xb = (next(x for x in self.asks() if x["id"] == i) for i in (a, b))
        self.assertEqual((xa["answered"]["text"], xa["answered"]["how"]), ("Accept “Dark theme”", "accept"))
        self.assertEqual([h[1].count("Accept “Dark theme”") for h in self.held], [1])
        self.assertEqual((self.pa.is_open(xb), "accepting" in xb, "claim" in xb, self.task(other)["state"]),
                         (True, False, False, "ready"))

    def test_only_the_person_taps_accept(self):
        ref = self.ready("Dark theme")
        a = self.asked("Merge Dark theme?", accept_task=ref)["ask"]
        rev = str(self.pa.rev_of(self.asks()[0]))
        code, _, err = self.cli("ask-answer", a, "--accept", "--rev", rev, "--folder", self.folder,
                                env={"HC_TERMINAL_ID": "t5"})
        self.assertNotEqual(code, 0)
        self.assertEqual(self.task(ref)["state"], "ready")

    def edit_task(self, ref, **kw):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(kw)
            s.dirty = True

    def test_a_card_asked_again_since_is_read_again(self):
        # review of #756: a tap binds to the card's revision as it showed; asked again since, it is refused
        a = self.asked("Ship today?")["ask"]
        shown = self.pa.rev_of(self.asks()[0])
        # Shepherdr's hold on #756: asked again in the same millisecond is still a new revision
        with mock.patch.object(self.pa, "now", lambda: shown):
            self.asked("Ship today? The fix is in.", ask=a)
        self.assertGreater(self.pa.rev_of(self.asks()[0]), shown)
        self.refused(self.answered, "card changed", "Read it again", ask=a, text="Yes", rev=shown)
        self.assertTrue(self.pa.is_open(self.asks()[0]))
        self.assertEqual(self.held, [])
        self.answered(a, "Yes", rev=self.pa.rev_of(self.asks()[0]))
        self.assertEqual(self.asks()[0]["answered"]["text"], "Yes")

    def test_an_answer_never_comes_from_an_agents_terminal(self):
        a = self.asked()["ask"]
        for env in ({"HC_TERMINAL_ID": "t5"}, {"HC_TERMINAL_SOCKET": "/x/sock"}):
            with mock.patch.dict(os.environ, env):
                self.refused(self.answered, "never from an agent's terminal", ask=a, text="Yes")
        self.assertEqual(self.held, [])
        self.assertTrue(self.pa.is_open(self.asks()[0]))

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
            try:
                code = cli.main()
            except SystemExit as e:   # argparse refuses an option it doesn't have
                code = e.code
        return code, ran, err.getvalue()

    def test_an_agent_cant_answer_by_a_job_or_another_machine(self):
        # review of #756: the command's own check can't see the terminal once it runs as a job (--detach) or on
        # another machine (--on): refused before it goes anywhere, whichever way it is sent
        a = self.asked("Ship today?")["ask"]
        for lead in (["--detach"], ["--on", "mini"], []):
            code, ran, err = self.cli(*lead, "ask-answer", a, "--text=Yes", "--folder", self.folder, env={"HC_TERMINAL_ID": "t5"})
            self.assertEqual((code, ran), (1, []), lead)
            self.assertIn("never from an agent's terminal", err)
        self.assertTrue(self.pa.is_open(self.asks()[0]))
        # the person's own shell: answered
        code, ran, _ = self.cli("ask-answer", a, "--text=Later", "--folder", self.folder)
        self.assertEqual((code, ran), (0, []))
        self.assertEqual(self.asks()[0]["answered"]["text"], "Later")

    def test_words_that_look_like_a_flag_stay_words(self):
        # review of #756: the app sends the words as --text=<words>, so a reply "--accept" is never read as a flag
        ref = self.ready("Dark theme")
        a = self.asked("Merge Dark theme?")["ask"]
        code, _, _ = self.cli("ask-answer", a, "--text=--accept", "--folder", self.folder)
        self.assertEqual(code, 0)
        self.assertEqual(self.task(ref)["state"], "ready")
        x = self.asks()[0]["answered"]
        self.assertEqual((x["how"], x["text"]), ("words", "--accept"))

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

    def test_an_answer_goes_to_whoever_asked_and_says_whose_card_to_another(self):
        """dmalis/shepherdr#1172: an answer came to an Assistant for a card it never made, with no way to tell who made
        it. The one that asked gets it while it runs as the space's Assistant, even beside another there; once it ended,
        the space's Assistant now gets it, told whose card it was."""
        import shepherdr_task.base as base
        live = {"t5": {"state": "live", "labels": dict(ASSISTANT), "foreground": {"name": "claude"}}}
        a = self.asked()["ask"]
        self.coordinator = "t7"   # a second Assistant in the space, listed first
        with mock.patch.object(base, "hc_json", lambda *args: live.get(args[1]) if args[:1] == ("get",) else None):
            out = self.answered(a, "Ship it")
        self.assertEqual(out["to"], "t5")
        self.assertIn("The person answered your question “Ship the dark theme first?”: Ship it", self.held[0][1])
        # its agent exited, a plain shell left in its terminal: the space's Assistant now, never the shell
        live["t5"]["foreground"] = {"name": "bash", "argv": ["bash"]}
        c = self.asked("Which colour?")["ask"]
        with mock.patch.object(base, "hc_json", lambda *args: live.get(args[1]) if args[:1] == ("get",) else None):
            self.assertEqual(self.answered(c, "Blue")["to"], "t7")
        self.held.pop()
        # it ended before the next answer: the space's Assistant now gets it, and is told it wasn't its own
        b = self.asked("Rename it?")["ask"]
        with mock.patch.object(base, "hc_json", lambda *args: None):
            out = self.answered(b, "Keep the name")
        self.assertEqual(out["to"], "t7")
        line = self.held[1][1]
        self.assertIn(f'ask="{b}"', line)
        self.assertIn("this space's earlier Assistant (t5, now ended) asked on its card “Rename it?”", line)
        self.assertIn("You didn't ask it", line)
        self.assertNotIn("your question", line)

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

    def failing_saves(self, *which):
        """The list's saves numbered from 1 from here on: those in `which` fail (as a full disk would), after their
        work in the lock is done."""
        import shepherdr_task.durable as durable
        Store, real, n = self.store_mod.Store, self.store_mod.Store.save, [0]

        def save(s):
            n[0] += 1
            if n[0] in which:
                raise durable.NotSaved("disk full")
            return real(s)
        p = mock.patch.object(Store, "save", save)
        p.start()
        self.addCleanup(p.stop)
        return p

    def test_a_reply_is_queued_once_when_a_list_save_fails(self):
        # Shepherdr's hold on #756: an answer held before its save, the save failing, then held again by the retry
        a = self.asked()["ask"]
        self.resting = False
        import shepherdr_task.durable as durable
        p = self.failing_saves(1)   # the answer's own save: nothing held, nothing answered; the person sends it again
        with self.assertRaises(durable.SaveError):
            self.answered(a, "Ship it")
        self.assertEqual((self.held, self.pa.is_open(self.asks()[0])), ([], True))
        p.stop()
        p = self.failing_saves(2, 3)   # saved; its hold's saves fail: the hold is known by its mark, never held twice
        out = self.answered(a, "Ship it")
        p.stop()
        self.assertEqual(out["to"], "t5")
        self.assertEqual(len(self.held), 1)
        self.assertNotIn("queued", self.asks()[0]["answered"])
        self.news_pass()
        self.news_pass()
        self.assertEqual(len(self.held), 1)
        self.assertIn("queued", self.asks()[0]["answered"])
        self.resting = True
        self.news_pass()
        self.news_pass()
        self.assertFalse(self.pa.untold(self.asks()[0]))
        self.assertEqual(len(self.held), 1)

    def test_a_new_try_whose_save_failed_is_never_held_again(self):
        # Shepherdr's hold on #756: a lost answer's new try is held, its list save fails; the next pass finds that try
        # by its mark, held already
        a = self.asked()["ask"]
        self.resting = False
        self.answered(a, "Ship it")
        [m] = list(self.marks)
        self.marks[m] = ("lost", "t5")
        import shepherdr_task.durable as durable
        p = self.failing_saves(1)
        with self.assertRaises(durable.SaveError), self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.pa.tell_pass(s)
        p.stop()
        self.assertEqual(len(self.held), 2)
        self.news_pass()
        self.news_pass()
        self.assertEqual(len(self.held), 2)
        x = self.asks()[0]["answered"]
        self.assertEqual((x["tries"], "queued" in x), (1, True))

    def test_switched_off_only_new_asks_stop(self):
        # review of #756: off, the Assistant is told to use its question tool for a new one; the questions it already
        # asked stay open until the person answers them on their cards or it withdraws them
        a = self.asked()["ask"]
        b = self.asked("Rename the project?")["ask"]
        path = os.path.join(self.folder, "settings-off.json")
        with open(path, "w") as f:
            json.dump({"everywhere": {"plugins_off": ["person-asks"]}}, f)
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path}):
            self.refused(self.asked, "question cards are off", "question tool", "already asked", q="Ship today?")
            self.assertEqual([self.pa.is_open(x) for x in self.asks()], [True, True])
            self.answered(a, "Yes, dark first")
            self.assertEqual(self.asked(q="", ask=b, settled=True), {"ask": b, "withdrawn": True})
        [x, y] = self.asks()
        self.assertEqual((x["id"], x["answered"]["text"], self.pa.is_open(x)), (a, "Yes, dark first", False))
        self.assertEqual((y["id"], self.pa.is_open(y)), (b, False))

    def test_the_news_pass_hands_over_kept_answers(self):
        """dmalis/shepherdr#756 pins news_pass's hook: a list with an untold answer is read to write, and tell_pass runs."""
        import inspect
        import shepherdr_task.news as news
        src = inspect.getsource(news.news_pass)
        self.assertIn("person_ask.any_untold(d)", src)
        self.assertIn("person_ask.tell_pass(s)", src)
        self.assertIn("held_pass(report)", src)

    def test_the_seams_it_relies_on(self):
        """dmalis/shepherdr#756 pins upstream's names it calls: an alert hook, the news hold and its send."""
        import inspect
        import shepherdr_task.cli as cli
        import shepherdr_task.link as link
        import shepherdr_task.news as news
        self.assertIn("cmd_ask_person", inspect.getsource(self.commands.cmd_alert))
        self.assertIn('\ndef hold(address, text, how="send"', inspect.getsource(news))
        self.assertIn("\ndef held_pass(report, only=None", inspect.getsource(news))
        self.assertIn("\ndef news_send(address, text, check=True", inspect.getsource(news))
        self.assertIn('if ok in ("held", "kept"):', inspect.getsource(news))  # dmalis/shepherdr#741 keeps them held
        self.assertIn("ask-answer", link.ACTIONS)  # the person's tap on another machine's card runs there whole
        src = inspect.getsource(cli.main)
        for words in ('"--ask", nargs="?", const=""', 'cmd("ask-answer", cmd_ask_answer'):
            self.assertIn(words, src)


class SettingRequest(unittest.TestCase):
    """#928: an Assistant's request for a project setting only the developer changes (alert --ask --setting): one card
    under Needs you with the value now and the one it recommends, closed when the developer answers it or the setting
    moves (docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10c: a project setting's request")."""
    setUp = PersonAsks.setUp
    run_cmd, add, task = PersonAsks.run_cmd, PersonAsks.add, PersonAsks.task
    answered, asks, refused = PersonAsks.answered, PersonAsks.asks, PersonAsks.refused

    def asked(self, q="Two review rounds for this project?", **kw):
        kw.setdefault("setting", "review_rounds=2")
        return PersonAsks.asked(self, q, **kw)

    def rounds(self, n, *, where=None):
        import shepherdr_task.settings as settings
        with open(settings.SETTINGS, "w") as f:
            json.dump(where if where is not None else {"repos": {self.folder: {"tasks": {"review_rounds": n}}}}, f)

    def passed_news(self):
        import shepherdr_task.store as store
        with store.Store(store.locate(self.folder)) as s:
            self.pa.tell_pass(s)

    def test_it_keeps_the_setting_its_value_now_and_the_value_asked_for(self):
        self.rounds(1)
        out = self.asked(body="One round let two bugs through this week.")
        self.assertEqual((out["setting"], out["again"]), ({"key": "tasks.review_rounds", "value": 2, "was": 1}, False))
        [x] = self.asks()
        self.assertEqual((x["q"], x["why"], x["setting"], x["space"]),
                         ("Two review rounds for this project?", "One round let two bugs through this week.",
                          {"key": "tasks.review_rounds", "value": 2, "was": 1}, "sp1"))
        self.assertTrue(self.pa.is_open(x))
        self.assertNotIn("choices", x)   # the card's own Set and Keep, never an agent's buttons
        self.assertEqual(self.held, [])  # nothing sent to anyone: it waits on the developer

    def test_its_value_is_read_by_the_settings_declaration(self):
        self.rounds(None, where={})   # nothing set: Shepherdr's default (no review)
        for given, key, value in (("tasks.must_fix=blocker", "tasks.must_fix", "blocker"),
                                  ("Must fix=Everything", "tasks.must_fix", "minor"),
                                  # #603: each a change from Shepherdr's defaults (checks, Proof off, Approvals Auto)
                                  ("merge=Your Assistant decides", "tasks.merge", "decides"),
                                  ("proof=on", "tasks.proof", True),
                                  ("decides=person", "tasks.decides", "person"),
                                  # #1154: a switch the person said yes to, asked by its key or by its row's label
                                  ("land_up_to_date=off", "tasks.land_up_to_date", False),
                                  ("Land only up to date=no", "tasks.land_up_to_date", False)):
            out = self.asked(f"Change {key}?", setting=given)
            self.assertEqual((out["setting"]["key"], out["setting"]["value"]), (key, value), given)

    def test_only_a_setting_its_card_can_set_and_only_a_change(self):
        self.rounds(1)
        self.refused(self.asked, "isn't a project setting", "Nothing was asked.", setting="tasks.nonsense=1")
        self.refused(self.asked, "Base branch", "can't be set from a card", setting="tasks.base=dev")
        self.refused(self.asked, "Review rounds", "takes", "Nothing was asked.", setting="review_rounds=9")
        self.refused(self.asked, "Must fix", "takes", setting="must_fix=whatever")
        self.refused(self.asked, "key=value", setting="review_rounds")
        self.refused(self.asked, "Review rounds is 1 already", "Nothing was asked.", setting="review_rounds=1")
        self.refused(self.asked, "its own Set and Keep", setting="review_rounds=2", choice=["Yes", "No"])
        self.assertEqual(self.asks(), [])

    def test_settings_that_cant_be_read_ask_nothing(self):
        import shepherdr_task.settings as settings
        with open(settings.SETTINGS, "w") as f:
            f.write("{not json")
        self.refused(self.asked, "couldn't be read", "Nothing was asked.")
        self.assertEqual(self.asks(), [])

    def test_the_same_setting_asked_again_is_one_card(self):
        self.rounds(1)
        first = self.asked()["ask"]
        again = self.asked("Three rounds, then?", setting="review_rounds=3")
        self.assertEqual((again["ask"], again["again"]), (first, True))
        [x] = self.asks()
        self.assertEqual((x["q"], x["setting"]["value"]), ("Three rounds, then?", 3))
        # another setting is another card
        self.assertNotEqual(self.asked("Blockers only?", setting="must_fix=blocker")["ask"], first)
        self.assertEqual(len(self.asks()), 2)

    def test_the_setting_moving_closes_it_and_tells_its_assistant(self):
        self.rounds(1)
        a = self.asked()["ask"]
        self.passed_news()   # nothing moved: it stays open, nothing told
        self.assertTrue(self.pa.is_open(self.asks()[0]))
        self.assertEqual(self.held, [])
        self.rounds(3)       # the developer chose another value in Settings: settled all the same
        self.passed_news()
        [x] = self.asks()
        self.assertFalse(self.pa.is_open(x))
        self.assertEqual((x["answered"]["how"], x["answered"]["text"]), ("setting", "Review rounds is 3 now: changed in Settings."))
        self.assertEqual(self.held, [("t5", f'<shepherdr-news event="answer" ask="{a}">The person answered your question '
                                            '“Two review rounds for this project?”: Review rounds is 3 now: changed in '
                                            'Settings.</shepherdr-news>', "news")])
        self.passed_news()   # once
        self.assertEqual(len(self.held), 1)

    def test_settings_that_cant_be_read_close_nothing(self):
        self.rounds(1)
        self.asked()
        import shepherdr_task.settings as settings
        with open(settings.SETTINGS, "w") as f:
            f.write("{not json")
        self.passed_news()
        self.assertTrue(self.pa.is_open(self.asks()[0]))

    def test_the_developers_answer_on_its_card_settles_it(self):
        self.rounds(1)
        a = self.asked()["ask"]
        self.answered(a, "Keep Review rounds at 1.")
        [x] = self.asks()
        self.assertEqual((self.pa.is_open(x), x["answered"]["how"]), (False, "words"))
        # an answer already given is never replaced by the setting's later move
        self.rounds(2)
        self.passed_news()
        self.assertEqual(self.asks()[0]["answered"]["text"], "Keep Review rounds at 1.")

    # ---- Set never writes a stale value (#928's follow-up): the service's Set first claims the card under its list's
    # lock (ask-answer --claim), then writes the setting through the settings file's one writer with the value the card
    # was asked over checked under that file's lock (test_authority.Expected), then answers with its claim
    def claimed(self, a, rev):
        return self.answered(a, claim=True, rev=rev)

    def withdrawn(self, a):
        return self.asked(q="", ask=a, settled=True, setting=None)

    def test_set_claims_the_card_as_it_showed(self):
        self.rounds(1)
        a = self.asked()["ask"]
        rev = self.asks()[0]["at"]
        out = self.claimed(a, rev)
        self.assertRegex(out["claim"], r"^[0-9a-f]{12}$")
        self.assertEqual((out["ask"], out["setting"], out["space"]),
                         (a, {"key": "tasks.review_rounds", "value": 2, "was": 1}, "sp1"))
        self.assertTrue(self.pa.is_open(self.asks()[0]))   # a claim answers nothing
        self.assertEqual(self.held, [])
        # a card read before it was asked again is refused, as an answer is
        a2 = self.asked("Blockers only?", setting="must_fix=blocker")["ask"]
        rev2 = self.asks()[1]["at"]
        self.refused(self.claimed, "asked again", "Nothing was set.", a=a2, rev=None)
        self.refused(self.claimed, "asked again", a=a2, rev=rev2 - 1)
        self.asked("Everything, then?", setting="must_fix=minor")
        self.refused(self.claimed, "asked again", "Nothing was set.", a=a2, rev=rev2)
        self.assertTrue(self.claimed(a2, self.asks()[1]["asked_again"])["claim"])
        self.refused(self.claimed, "isn't here any more", a="0" * 12, rev=rev)
        plain = self.asked("Ship it?", setting=None)["ask"]
        self.refused(self.claimed, "doesn't ask for a setting", "Nothing was set.", a=plain, rev=self.asks()[2]["at"])

    def test_a_withdrawal_between_show_and_set_writes_nothing(self):
        self.rounds(1)
        a = self.asked()["ask"]
        rev = self.asks()[0]["at"]
        self.withdrawn(a)   # after the card showed, before its Set
        self.refused(self.claimed, "withdrawn already: nothing was set.", a=a, rev=rev)

    def test_a_withdrawal_once_set_began_waits_for_it(self):
        self.rounds(1)
        a = self.asked()["ask"]
        rev = self.asks()[0]["at"]
        c = self.claimed(a, rev)["claim"]
        self.refused(self.withdrawn, "being set now", "Nothing was withdrawn.", a=a)
        self.refused(self.asked, "being set now", "Nothing was asked.", q="Three rounds, then?", setting="review_rounds=3")
        self.refused(self.answered, "being set now", "Nothing was answered.", ask=a, text="Keep Review rounds at 1.", rev=rev)
        self.rounds(2)        # its write landed
        self.passed_news()    # its own write never closes it as a change made in Settings while its Set is under way
        self.assertTrue(self.pa.is_open(self.asks()[0]))
        self.answered(a, "Set Review rounds to 2.", rev=rev, claimed=c)
        [x] = self.asks()
        self.assertEqual((self.pa.is_open(x), x["answered"]["text"], "claim" in x), (False, "Set Review rounds to 2.", False))
        self.withdrawn(a)     # closed already: nothing to wait for
        self.assertFalse(self.asks()[0].get("withdrawn"))

    def test_a_newer_setting_between_show_and_set_writes_nothing(self):
        self.rounds(1)
        a = self.asked()["ask"]
        rev = self.asks()[0]["at"]
        self.rounds(2)        # changed in Settings after the card showed
        self.refused(self.claimed, "This setting changed since the card showed: Review rounds is 2 now.", "Nothing was set.",
                     a=a, rev=rev)
        self.assertNotIn("claim", self.asks()[0])

    def test_a_double_set_writes_once(self):
        self.rounds(1)
        a = self.asked()["ask"]
        rev = self.asks()[0]["at"]
        c = self.claimed(a, rev)["claim"]
        self.refused(self.claimed, "being set already", "Nothing was set again.", a=a, rev=rev)
        self.rounds(2)
        self.answered(a, "Set Review rounds to 2.", rev=rev, claimed=c)
        self.refused(self.claimed, "answered already", "nothing was set.", a=a, rev=rev)
        self.refused(self.answered, "answered already", ask=a, text="Set Review rounds to 2.", rev=rev, claimed=c)
        self.assertEqual(len(self.held), 1)

    def test_a_set_whose_write_was_refused_frees_the_card(self):
        self.rounds(1)
        a = self.asked()["ask"]
        rev = self.asks()[0]["at"]
        c = self.claimed(a, rev)["claim"]
        self.answered(a, release=c[::-1])   # another Set's claim frees nothing
        self.refused(self.claimed, "being set already", a=a, rev=rev)
        self.assertEqual(self.answered(a, release=c), {"ask": a, "released": True})
        self.answered(a, "Keep Review rounds at 1.", rev=rev)
        self.assertEqual(self.asks()[0]["answered"]["text"], "Keep Review rounds at 1.")

    def test_a_set_that_died_holds_the_card_for_two_minutes_at_most(self):
        self.rounds(1)
        a = self.asked()["ask"]
        rev = self.asks()[0]["at"]
        self.claimed(a, rev)
        later = self.asks()[0]["claim"]["at"] + self.pa.CLAIM_MS
        with mock.patch.object(self.pa, "now", return_value=later):
            self.withdrawn(a)
        self.assertTrue(self.asks()[0]["withdrawn"])

    def test_the_news_pass_reads_a_list_with_an_open_request_to_write(self):
        import inspect
        import shepherdr_task.news as news
        self.assertIn("person_ask.any_open_setting(d)", inspect.getsource(news.news_pass))
        self.rounds(1)
        self.asked()
        import shepherdr_task.store as store
        [path] = store.store_files(self.folder)
        self.assertTrue(self.pa.any_open_setting(store.read_list(path)))


class AHeldSendIsNoDelivery(unittest.TestCase):
    """Shepherdr's hold on #756: the held queue's send found the Assistant's agent gone from the front just then
    (news_send "held"): its marked lines stay held as they are, never recorded as sent, and nothing is held twice.
    A throwaway held queue; hc is never run."""

    def setUp(self):
        import shutil
        import tempfile
        import shepherdr_task.news as news
        import shepherdr_task.held_marks as marks
        self.news, self.marks = news, marks
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.state = {"state": "live", "status": {"app": "claude", "state": "idle"}, "labels": {}}
        for obj, name, value in ((news, "HELD", os.path.join(tmp, "held.json")), (news, "STORE", tmp),
                                 (marks, "SENT", os.path.join(tmp, "sent.json")), (marks, "STORE", tmp),
                                 (marks, "GOING", os.path.join(tmp, "going.json")),
                                 (news, "hc_json", lambda *a: self.state), (news, "typing", lambda *a, **k: None)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def held(self):
        with open(self.news.HELD) as f:
            return json.load(f)

    def test_a_held_send_keeps_its_marked_lines(self):
        line = '<shepherdr-news event="answer" ask="a1b2c3">The person answered your question “Ship?”: Yes</shepherdr-news>'
        self.news.hold("t5", line, how="news", mark="person-ask:a1b2c3:1:0")
        sent, got = [], ["held"]

        def news_send(address, text, check=True, unheld=()):
            # as the real one: a send that finds its agent gone holds one markless copy of what it was given
            sent.append((address, text))
            if got[0] == "held":
                self.news.hold(address, text, how="news")
            return got[0]
        with mock.patch.object(self.news, "news_send", news_send):
            self.news.held_pass({})
            # held once, with its mark: the send's own copy comes off (dmalis/shepherdr#741)
            self.assertEqual(sent, [("t5", line)])
            self.assertEqual(self.marks.state(["person-ask:a1b2c3:1:0"]), {"person-ask:a1b2c3:1:0": "held"})
            self.assertEqual([(x["text"], x["mark"]) for x in self.held()["t5"]], [(line, "person-ask:a1b2c3:1:0")])
            got[0] = True   # its agent takes it now: sent, once
            self.news.held_pass({})
            self.news.held_pass({})
        self.assertEqual(len(sent), 2)
        self.assertEqual(self.marks.state(["person-ask:a1b2c3:1:0"]), {"person-ask:a1b2c3:1:0": "sent"})
        self.assertNotIn("t5", self.held())

    def test_sent_then_the_held_lists_save_fails_it_is_never_sent_again(self):
        # review of the hold on #756: the send went and its mark was recorded, then the held list's save failed, so the
        # line was still there on the next pass. It goes from the list, never sent twice; an unmarked line stays
        line = '<shepherdr-news event="answer" ask="a1b2c3">The person answered your question “Ship?”: Yes</shepherdr-news>'
        self.news.hold("t5", line, how="news", mark="person-ask:a1b2c3:1:0")
        self.news.hold("t6", "other news", how="news")
        sent = []

        def news_send(address, text, check=True, unheld=()):
            sent.append((address, text))
            return True
        real = self.news.held_messages

        def save_fails():
            import contextlib

            @contextlib.contextmanager
            def cm():
                with real() as held:
                    yield held
                    raise OSError("disk full")
            return cm()
        with mock.patch.object(self.news, "news_send", news_send):
            with mock.patch.object(self.news, "held_messages", save_fails), self.assertRaises(OSError):
                self.news.held_pass({}, only={"t5"})
            self.assertEqual([x["mark"] for x in self.held()["t5"]], ["person-ask:a1b2c3:1:0"], "its save failed")
            self.news.held_pass({})
            self.news.held_pass({})
        self.assertEqual(sent, [("t5", line), ("t6", "other news")])
        self.assertEqual(self.marks.state(["person-ask:a1b2c3:1:0"]), {"person-ask:a1b2c3:1:0": "sent"})
        self.assertEqual(self.held(), {})


if __name__ == "__main__":
    unittest.main()
