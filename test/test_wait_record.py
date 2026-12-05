"""dmalis/shepherdr "Needs you 6a: wait lifecycle": each inferred wait is kept where it happens (shepherdr_task/wait_record.py),
with an id, a generation, when it was first confirmed, its deadline and its outcome. Throwaway files; hc is never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import re
import sys
import unittest

import task_kit  # noqa: E402
import test_task_needs  # noqa: E402
import test_task_agent_state  # noqa: E402

sys.path.insert(0, task_kit.BIN)


class WaitLifecycle(unittest.TestCase):
    setUp = test_task_needs.AcceptCommandNews.setUp

    def run_pass(self, v, began=None, hc_up=True):
        """One news pass with the task's view `v` (its agent quiet), someone last writing to it at `began`."""
        import shepherdr_task.wait_record as wr  # noqa: F401
        m = self.mock
        with m.patch.object(self.news, "live_agents", return_value=[]), m.patch.object(self.news, "task_agents", return_value=([], [])), \
                m.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                m.patch.object(self.news, "stall_of", lambda *a: None), \
                m.patch.object(self.news, "turn_began", lambda t, a=None: began), \
                m.patch.object(self.news, "hc_json", lambda *a: {} if hc_up else None):
            self.news.news_pass({})
        return self.task.get("wait")

    def start(self):
        self.task.update(state="running", merged=False)
        self.run_pass({"status": "working", "needs": None, "why": None})  # a first look (or, later, back at work)

    def test_a_wait_is_kept_with_its_id_generation_first_and_deadline(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        w = self.run_pass(reply, began=1000)
        self.assertEqual((w["gen"], w["kind"], w["why"]), (1, "reply", "Which colour?"))
        self.assertRegex(w["id"], r"^[0-9a-f]{16}$")
        self.assertEqual(w["deadline"] - w["first"], 5 * 60000, "Ask me after: 5 minutes by default")
        # read again: the same wait, nothing moved
        again = self.run_pass(reply, began=1000)
        self.assertEqual((again["id"], again["first"], again["deadline"]), (w["id"], w["first"], w["deadline"]))
        # its news names it
        self.assertIn(f'wait="{w["id"]}"', self.sent[0][1])

    def test_a_replacement_question_in_the_same_status_is_a_new_wait(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        w1 = dict(self.run_pass(reply, began=1000))
        self.sent.clear()
        # its Shepherdr answered and the agent asked again, the task reading Needs you all along
        w2 = self.run_pass({**reply, "why": "Which size?"}, began=2000)
        self.assertNotEqual(w2["id"], w1["id"])
        self.assertEqual(w2["gen"], 2)
        self.assertGreaterEqual(w2["first"], w1["first"])
        self.assertEqual(w2["prev"]["id"], w1["id"])
        self.assertEqual(w2["prev"]["how"], "replaced")
        # told again, about the new wait
        self.assertEqual(len(self.sent), 1)
        self.assertIn(f'wait="{w2["id"]}"', self.sent[0][1])
        self.assertIn("Which size?", self.sent[0][1])

    def test_a_queued_line_about_a_replaced_wait_goes_unsaid(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        with self.mock.patch.object(self.news, "NEWS_SETTLE_MS", 10 ** 9):  # nothing settles: lines stay queued
            w1 = dict(self.run_pass(reply, began=1000))
            with open(self.news.NEWS) as f:
                self.assertEqual([x.get("wait") for x in json.load(f)["outbox"]], [w1["id"]])
            w2 = self.run_pass({**reply, "why": "Which size?"}, began=2000)
        with open(self.news.NEWS) as f:
            self.assertEqual([x.get("wait") for x in json.load(f)["outbox"]], [w2["id"]])
        self.sent.clear()
        self.run_pass({**reply, "why": "Which size?"}, began=2000)
        said = re.findall(r'wait="([0-9a-f]+)"', "\n".join(t for _, t in self.sent))
        self.assertEqual(said, [w2["id"]])

    def test_a_restart_keeps_first_seen_and_deadline(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        w = dict(self.run_pass(reply, began=1000))
        # shepherdr-task (and the scheduler) start again: the task list read back from disk, the news state lost
        self.store.data["tasks"][:] = json.loads(json.dumps(self.store.data["tasks"]))
        self.task = self.store.data["tasks"][0]
        os.remove(self.news.NEWS)
        self.run_pass({"status": "working", "needs": None, "why": None}, hc_up=False)  # a first look again (hc not up yet)
        after = self.run_pass(reply, began=1000)
        self.assertEqual({k: after[k] for k in ("id", "gen", "first", "deadline")}, {k: w[k] for k in ("id", "gen", "first", "deadline")})

    def test_unknown_keeps_it_as_it_was(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        w = dict(self.run_pass(reply, began=1000))
        # herdr-core can't be read: its agents look gone, yet nothing closes or replaces the wait
        self.assertEqual(self.run_pass({"status": "needs", "needs": "stopped", "why": "Agent stopped"}, hc_up=False), w)
        self.assertEqual(self.run_pass({"status": "working", "needs": None, "why": None}, hc_up=False), w)

    def test_how_a_wait_ends(self):
        for view, how in (({"status": "working", "needs": None, "why": None}, "moved-on"),
                          ({"status": "needs", "needs": "asks", "why": "Asks permission"}, "person"),
                          ({"status": "needs", "needs": "stopped", "why": "Stopped by you.", "stopped_by": "you"}, "paused")):
            with self.subTest(how=how):
                self.task.pop("wait", None)
                self.start()
                w = dict(self.run_pass({"status": "needs", "needs": "attention", "why": "Checks failing"}))
                ended = self.run_pass(view)
                self.assertEqual((ended["id"], ended["outcome"]["how"]), (w["id"], how))
        # a task gone (done) closes its wait too
        self.task.pop("wait", None)
        self.start()
        self.run_pass({"status": "needs", "needs": "attention", "why": "Checks failing"})
        self.task["state"] = "done"
        self.assertEqual(self.run_pass({"status": "done", "needs": None, "why": None})["outcome"]["how"], "gone")

    def test_a_wait_handed_up_before_the_persons_stop_stays_open_while_paused(self):
        """dmalis/shepherdr#756: the person's Stop pauses only new waits; one already theirs stays where it was."""
        self.start()
        w = self.run_pass({"status": "needs", "needs": "reply", "why": "Which port?"}, began=1000)
        w["up"] = {"at": 5, "what": "Which port?", "lead": w["id"]}  # handed up (hand_up.py)
        paused = self.run_pass({"status": "needs", "needs": "stopped", "why": "Stopped by you.", "stopped_by": "you"})
        self.assertEqual((paused["id"], paused.get("outcome")), (w["id"], None))
        # settled: the Stop pauses it as any other
        paused["up"]["settled"] = 9
        self.assertEqual(self.run_pass({"status": "needs", "needs": "stopped", "why": "Stopped by you.", "stopped_by": "you"})["outcome"]["how"], "paused")

    def test_back_within_a_moment_is_the_same_wait(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        w = dict(self.run_pass(reply, began=1000))
        self.run_pass({"status": "working", "needs": None, "why": None}, began=1000)
        back = self.run_pass(reply, began=1000)
        self.assertEqual((back["id"], back["first"], back.get("outcome")), (w["id"], w["first"], None))

    def test_the_same_question_after_a_reply_keeps_its_wait_and_deadline(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        w = dict(self.run_pass(reply, began=1000))
        self.assertTrue(self.store.data.get("wait_records"), "the list says it keeps wait records")
        # Shepherdr wrote to it ("noted") and it asked the same again: a reply never moves the deadline
        again = self.run_pass(reply, began=2000)
        self.assertEqual((again["id"], again["first"], again["deadline"]), (w["id"], w["first"], w["deadline"]))
        # it went to work on that reply a while, then asked the same again before its deadline: still the same wait
        self.run_pass({"status": "working", "needs": None, "why": None}, began=2000)
        later = self.news.now() + 3 * 60000
        with self.mock.patch.object(self.news.wait_record, "now", lambda: later):
            back = self.run_pass(reply, began=3000)
        self.assertEqual((back["id"], back["deadline"], back.get("outcome")), (w["id"], w["deadline"], None))
        # only the stock words: which turn it is says which question
        stock = {"status": "needs", "needs": "reply", "why": "Waits for your reply"}
        s1 = dict(self.run_pass(stock, began=4000))
        self.assertNotEqual(s1["id"], w["id"])
        self.assertNotEqual(self.run_pass(stock, began=5000)["id"], s1["id"])

    def test_a_failed_lookup_holds_its_news_as_it_was(self):
        self.start()
        reply = {"status": "needs", "needs": "reply", "why": "Which colour?"}
        with self.mock.patch.object(self.news, "NEWS_SETTLE_MS", 10 ** 9):
            w = dict(self.run_pass(reply, began=1000))
        with open(self.news.NEWS) as f:
            queued = json.load(f)["outbox"]
        self.sent.clear()
        # herdr-core can't say what its agents do: no false stop, the queued line kept and not sent yet
        self.assertEqual(self.run_pass({"status": "needs", "needs": "stopped", "why": "Agent stopped"}, hc_up=False), w)
        with open(self.news.NEWS) as f:
            self.assertEqual(json.load(f)["outbox"], queued)
        self.assertEqual(self.sent, [])
        # read again: the line goes, about the wait it was about
        self.run_pass(reply, began=1000)
        self.assertEqual(len(self.sent), 1)
        self.assertIn(f'event="waiting" needs="reply" wait="{w["id"]}"', self.sent[0][1])

    def test_words_that_ask_nothing_are_a_statement(self):
        """Stalls 4b: a reply wait read from its worker's words that ask nothing ("Already fixed, to close: #287 …", as
        a worker said after fixing a failed check) records no action only the person can take: kept as a statement, so
        its deadline never hands it to the person (web/shared/attention.ts). Its Assistant is told all the same."""
        said = {"status": "needs", "needs": "reply", "why": "Already fixed, to close: #287 #288"}
        cases = (
            ("a statement", said, None, True),
            ("a question in its words", {**said, "why": "Which colour?"}, None, False),
            # its status line says why it rests, and its last message asks: the question counts
            ("a status line while its message asks", {**said, "why": "Plan ready"}, "Go with plan A or B?", False),
            ("nothing said since someone wrote", {**said, "why": "Waits for your reply"}, None, False),
            ("out of review rounds", {**said, "why": "Out of review rounds"}, None, False),
            # review round 1: words that ask someone for something are an ask, "?" or not (live ones)
            ("a go asked for", {**said, "why": "Waiting for your go on the merge"}, None, False),
            ("a sign-in asked for", {**said, "why": "Needs your sign-in in browser"}, None, False),
            ("a read held on", {**said, "why": "Holding: waiting on your Codex read"}, None, False),
            ("a report", {**said, "why": "Privacy fix up: #262"}, None, True),
        )
        for name, view, asked, statement in cases:
            with self.subTest(name), self.mock.patch.object(self.news, "last_question", lambda t, a=None: asked):
                self.task.pop("wait", None)
                self.start()
                self.sent.clear()
                w = self.run_pass(view, began=1000)
                self.assertEqual(w.get("statement", False), statement)
                self.assertEqual(w["deadline"] - w["first"], 5 * 60000, "its deadline is kept, for the record")
                self.assertEqual(len(self.sent), 1, "its Assistant is told, as for any reply wait")
                self.assertIn(f'event="waiting" needs="reply" wait="{w["id"]}"', self.sent[0][1])

    def test_a_question_after_a_statement_is_a_new_wait_with_a_deadline(self):
        self.start()
        with self.mock.patch.object(self.news, "last_question", lambda t, a=None: None):
            w1 = dict(self.run_pass({"status": "needs", "needs": "reply", "why": "Fixed the check"}, began=1000))
        with self.mock.patch.object(self.news, "last_question", lambda t, a=None: "Ship it now?"):
            w2 = self.run_pass({"status": "needs", "needs": "reply", "why": "Ship it now?"}, began=2000)
        self.assertTrue(w1["statement"])
        self.assertNotEqual(w2["id"], w1["id"])
        self.assertNotIn("statement", w2)

    def test_a_question_under_the_same_status_line_is_a_new_wait(self):
        """Review round 1: its status line stays "Fixed the check" while its last message asks now: a new wait with its
        deadline, told again, never the quiet statement's."""
        self.start()
        resting = {"status": "needs", "needs": "reply", "why": "Fixed the check"}
        with self.mock.patch.object(self.news, "last_question", lambda t, a=None: None):
            w1 = dict(self.run_pass(resting, began=1000))
        with self.mock.patch.object(self.news, "last_question", lambda t, a=None: "Can I use your window for 30 seconds?"):
            w2 = dict(self.run_pass(resting, began=1000))
            again = dict(self.run_pass(resting, began=1000))
        self.assertTrue(w1["statement"])
        self.assertNotEqual(w2["id"], w1["id"])
        self.assertNotIn("statement", w2)
        self.assertEqual(w2["prev"]["id"], w1["id"])
        self.assertEqual(len([x for x in self.sent if "event=\"waiting\"" in x[1]]), 2, "told again, under its new id")
        self.assertEqual((again["id"], again["deadline"]), (w2["id"], w2["deadline"]), "then the same wait")

    def test_an_open_wait_kept_before_this_is_classified_in_place(self):
        """Review round 1: an open wait kept before the upgrade (no statement field) is read again: its id, first,
        deadline and hand-up stay; one that asks nothing is a statement from then on."""
        self.start()
        resting = {"status": "needs", "needs": "reply", "why": "Fixed the check"}
        with self.mock.patch.object(self.news, "last_question", lambda t, a=None: None):
            w = self.run_pass(resting, began=1000)
            w.pop("statement")
            w["up"] = up = {"at": w["first"], "what": "Fixed the check", "lead": w["id"]}
            old = dict(w)
            sent = len(self.sent)
            now = self.run_pass(resting, began=1000)
        self.assertTrue(now["statement"])
        self.assertEqual([now[k] for k in ("id", "gen", "first", "deadline", "up")], [old[k] for k in ("id", "gen", "first", "deadline")] + [up])
        self.assertEqual(len(self.sent), sent, "nothing told again")

    def test_an_answered_ask_then_a_statement_is_one_wait_told_once(self):
        """Review round 1: an answer to a typed ask lands, and its worker rests on a statement before the next pass
        (this pass's view still reads the question). The new wait takes the statement's words, mark and class at once:
        quiet even with Ask me after: right away, and the next pass reads the same wait, never a second one."""
        import shepherdr_task.agents as agents
        self.start()
        self.task.update(ask={"id": "d" * 16, "q": "Can I ship this?", "at": 100, "outcome": {"how": "answered", "at": 200}},
                         wait={"id": "d" * 16, "gen": 1, "kind": "reply", "typed": True, "why": "Can I ship this?",
                               "mark": "ask:" + "d" * 16, "first": 100, "deadline": 400, "answer": {"at": 200, "how": "answered"}})
        self.sent.clear()
        p = self.mock.patch.object
        with p(self.news, "last_question", lambda t, a=None: None), p(self.news, "settings_for", lambda *a: {"tasks": {"ask_after": 0}}), \
                p(self.news, "written_since", lambda t, at, **k: at == 200), \
                p(agents, "own_line", lambda t, *a: None), p(agents, "last_words", lambda t, *a: "Fixed the check."):
            w1 = dict(self.run_pass({"status": "needs", "needs": "reply", "why": "Can I ship this?"}, began=300))
            w2 = dict(self.run_pass({"status": "needs", "needs": "reply", "why": "Fixed the check."}, began=300))
        self.assertEqual((w1["why"], w1["mark"], w1.get("statement")), ("Fixed the check.", "words:fixed the check.", True))
        self.assertEqual(w1["deadline"], w1["first"], "Ask me after: right away")
        self.assertEqual(w2["id"], w1["id"], "the next pass reads the same wait")
        told = [x[1] for x in self.sent if 'event="waiting"' in x[1]]
        self.assertEqual(len(told), 1, told)
        self.assertIn("Fixed the check.", told[0])

    def test_the_person_s_prompt_is_no_inferred_wait(self):
        self.start()
        self.assertIsNone(self.run_pass({"status": "needs", "needs": "asks", "why": "Asks permission"}))
        self.assertIsNone(self.run_pass({"status": "needs", "needs": "stopped", "why": "Stopped by you.", "stopped_by": "you"}))


class OverviewWaits(unittest.TestCase):
    """The home Assistant's overview: a queued line about a wait a newer line on the same task replaced never goes."""
    setUp, round, overview = test_task_agent_state.HomeLead.setUp, test_task_agent_state.HomeLead.round, test_task_agent_state.HomeLead.overview
    CFG = test_task_agent_state.HomeLead.CFG

    def test_a_replaced_wait_never_reaches_the_overview(self):
        world, t = {"mini": dict(task_kit.home_world()["mini"], links=[], linked_by=0)}, 10 ** 12
        # "Which colour?" waits in the overview queue (its Assistant was busy), then "Which size?" replaces it
        path = os.path.join(self.store, ".home-mini.json")
        with open(path, "w") as f:
            json.dump({"at": 0, "outbox": [{"to": "home:local", "line": '<shepherdr-overview task="SHOP-7" event="waiting" wait="w1">~/shop: Which colour?</shepherdr-overview>',
                                            "at": t - 60000, "wait": "w1", "of": ["", "SHOP-7"]}]}, f)
        world["mini"]["news"] = [{"to": "t9", "space": "sp-shop", "folder": "~/shop", "lines": [
            '<shepherdr-news task="SHOP-7" event="waiting" needs="reply" wait="w2">SHOP-7 is waiting: Which size?</shepherdr-news>']}]
        sent = self.round(world, "mini", at=t)
        lines = [l for _, l in self.overview(sent)]
        self.assertEqual([l.split(">", 1)[1].split("<")[0] for l in lines], ["~/shop: SHOP-7 is waiting: Which size?"])
        self.assertIn('wait="w2"', lines[0])


class AnsweredWaitsCloseThemselves(unittest.TestCase):
    """A wait closes once its agent moves past it, whichever way the answer reached it, recorded with how (`via`): its
    answer (`shepherdr-answer`), a message typed into its chat or sent from its Assistant's terminal, its worker's own
    work, its ready. The live case: a worker asked its Assistant to rerun its tests, was answered by `answer --wait`,
    worked on and rested, and its wait stayed open for hours."""
    setUp = WaitLifecycle.setUp
    run_pass = WaitLifecycle.run_pass
    start = WaitLifecycle.start
    ASK = "e" * 16
    Q = "Could you run the same 13 files and make gate again?"
    ANSWER = f'<shepherdr-answer task="BD-210" wait="{"e" * 16}">Ran: 329 passed, gate PASS.</shepherdr-answer>'

    def asked(self, answered=True):
        """Its worker's typed ask (first 100) and its wait, answered at 200 when `answered`."""
        self.start()
        out = {"outcome": {"how": "answered", "at": 200}} if answered else {}
        self.task.update(ask={"id": self.ASK, "q": self.Q, "at": 100, **out},
                         wait={"id": self.ASK, "gen": 1, "kind": "reply", "typed": True, "why": self.Q, "mark": "ask:" + self.ASK,
                               "first": 100, "deadline": 400, **({"answer": {"at": 200, "how": "answered"}} if answered else {})})

    def after(self, view, written, pid_at=200):
        """One pass with view; `written`: what someone last wrote to its agent after pid_at, else None."""
        p = self.mock.patch.object
        with p(self.news, "last_question", lambda t, a=None: None), \
                p(self.news, "written_since", lambda t, at, **k: dict(written, at=at + 1) if written and at >= pid_at - 100 else None):
            self.run_pass(view, began=300)
        return self.task["wait"] if self.task["wait"]["id"] == self.ASK else self.task["wait"].get("prev")

    def test_its_answer_reached_it_and_it_rested_again(self):
        self.asked()
        w = self.after({"status": "needs", "needs": "reply", "why": "Holding until auth's field is live."},
                       {"from": None, "words": self.ANSWER})
        self.assertNotEqual(self.task["wait"]["id"], self.ASK, "what it waits on now is a new wait")
        self.assertEqual((w["id"], w["how"], w["via"]), (self.ASK, "moved-on", "answer"))

    def test_its_answer_reached_it_and_it_works_on(self):
        self.asked()
        w = self.after({"status": "working", "needs": None, "why": None}, {"from": None, "words": self.ANSWER})
        self.assertEqual(w["outcome"], {"how": "moved-on", "at": w["outcome"]["at"], "via": "answer"})

    def test_a_reply_typed_into_its_chat(self):
        self.asked(answered=False)
        w = self.after({"status": "working", "needs": None, "why": None}, {"from": None, "words": "Ran them: all green."})
        self.assertEqual((w["outcome"]["how"], w["outcome"]["via"]), ("moved-on", "message"))
        self.assertNotIn("from", w["outcome"])

    def test_a_message_from_its_assistant_s_terminal(self):
        self.asked(answered=False)
        w = self.after({"status": "working", "needs": None, "why": None}, {"from": "t10", "words": "Ran them: all green."})
        self.assertEqual((w["outcome"]["how"], w["outcome"]["via"], w["outcome"]["from"]), ("moved-on", "message", "t10"))

    def test_an_answer_not_yet_landed_keeps_it_open(self):
        self.asked()
        w = self.after({"status": "working", "needs": None, "why": None}, None)
        self.assertNotIn("outcome", w, "a background turn before its answer landed is no moving on")

    def test_its_worker_at_work_past_an_inferred_wait(self):
        self.start()
        w = dict(self.run_pass({"status": "needs", "needs": "reply", "why": "Which colour?"}, began=1000))
        self.after({"status": "working", "needs": None, "why": None}, None)
        ended = self.task["wait"]
        self.assertEqual((ended["id"], ended["outcome"]["how"], ended["outcome"]["via"]), (w["id"], "moved-on", "work"))

    def test_its_ready(self):
        self.asked()
        self.task["state"] = "ready"
        w = self.after({"status": "ready", "needs": None, "why": None}, None)
        self.assertEqual((w["outcome"]["how"], w["outcome"]["via"]), ("moved-on", "ready"))


class AskAfter(unittest.TestCase):
    def test_minutes_right_away_or_the_default(self):
        sys.path.insert(0, task_kit.BIN)
        from shepherdr_task.wait_record import ask_after_ms
        self.assertEqual([ask_after_ms({"tasks": {"ask_after": v}}) for v in (10, 0, "now", "right away", None, "soon", True, -3)],
                         [600000, 0, 0, 0, 300000, 300000, 300000, 300000])
        self.assertEqual(ask_after_ms(None), 300000)


class OneWaitOneSince(unittest.TestCase):
    """"One wait, one since": a task's run of waits keeps when it began (`began`) across retries, a reply from Shepherdr
    and restarts, so its header never resets its "since" while the same wait goes on (the live case: "Waiting on
    Shepherdr since 17:55", then 18:06 after an install, the worker still waiting). Each question keeps its own first
    and deadline."""
    setUp = test_task_needs.AcceptCommandNews.setUp
    run_pass, start = WaitLifecycle.run_pass, WaitLifecycle.start

    def at(self, ms, v, began=None):
        import shepherdr_task.wait_record as wr
        with self.mock.patch.object(wr, "now", return_value=ms):
            w = self.run_pass(v, began=began)
        return dict(w) if w else w

    def test_a_replacing_question_keeps_when_the_wait_began(self):
        self.start()
        t0 = 10 ** 12
        w1 = self.at(t0, {"status": "needs", "needs": "reply", "why": "Retry the reviewer?"}, began=1)
        self.assertEqual(w1["began"], w1["first"])
        w2 = self.at(t0 + 11 * 60_000, {"status": "needs", "needs": "reply", "why": "Holding for the fix"}, began=2)
        self.assertNotEqual(w2["id"], w1["id"])
        self.assertEqual(w2["first"], t0 + 11 * 60_000, "its own first: its deadline is its own")
        self.assertEqual(w2["deadline"], t0 + 16 * 60_000)
        self.assertEqual(w2["began"], t0, "the same run of waits: since when it began")

    def test_a_short_turn_or_a_keep_holding_between_keeps_it_a_long_turn_does_not(self):
        self.start()
        t0 = 10 ** 12
        reply = {"status": "needs", "needs": "reply", "why": "Waits for your reply"}
        self.at(t0, reply, began=t0 - 1)
        # Shepherdr wrote "keep holding", its worker worked a moment and rests again: the same run
        self.at(t0 + 60_000, {"status": "working", "needs": None, "why": None}, began=t0 + 50_000)
        w2 = self.at(t0 + 3 * 60_000, reply, began=t0 + 50_000)
        self.assertEqual(w2["began"], t0)
        # a long turn of work after it: a new run, since now
        self.at(t0 + 4 * 60_000, {"status": "working", "needs": None, "why": None}, began=t0 + 230_000)
        w3 = self.at(t0 + 30 * 60_000, reply, began=t0 + 230_000)
        self.assertEqual(w3["began"], t0 + 30 * 60_000)

    def test_the_person_s_stop_starts_a_new_run(self):
        import shepherdr_task.wait_record as wr
        self.assertEqual(wr.began_of({"id": "a", "first": 5, "outcome": {"how": "paused", "at": 99}}, 100, 100), 100)
        self.assertEqual(wr.began_of({"id": "a", "first": 5, "outcome": {"how": "person", "at": 99}}, 100, 100), 100)
        self.assertEqual(wr.began_of({"id": "a", "first": 5, "outcome": {"how": "moved-on", "via": "ready", "at": 99}}, 100, 100), 100)
        self.assertEqual(wr.began_of({"id": "a", "first": 5, "began": 2, "outcome": {"how": "moved-on", "via": "message", "at": 99}}, 100, 100), 2)
        self.assertEqual(wr.began_of(None, 100, 100), 100)

    def test_the_overdue_row_counts_from_when_the_run_began(self):
        from shepherdr_task import overdue
        self.task.update(state="running", wait={"id": "abcd", "gen": 3, "kind": "reply", "why": "Holding", "mark": "words:holding",
                                                "first": 5_000, "began": 1_000, "deadline": 9_000})
        lst = type("L", (), {"slug": "x", "key": staticmethod(lambda t: "T-1")})()
        rows = overdue.of_task(lst, self.task, {})
        self.assertEqual(rows[0]["since"], 1_000)


if __name__ == "__main__":
    unittest.main()
