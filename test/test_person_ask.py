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
        self.me, self.held, self.passed = dict(ASSISTANT), [], []
        patches = [mock.patch.object(pa, "caller", lambda: self.me),
                   mock.patch.object(launch, "coordinator_in", lambda space: "t5" if space == "sp1" else None),
                   mock.patch.object(news, "hold", lambda addr, text, how="send", **kw: self.held.append((addr, text, how))),
                   mock.patch.object(news, "held_pass", lambda report, only=None: self.passed.append(only)),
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

    def answered(self, ask, text="", accept=False):
        return self.run_cmd(self.pa.cmd_ask_answer, ask_id=ask, text=text, accept=accept)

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
