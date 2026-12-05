"""Waits wake when they clear (dmalis/shepherdr#1121): a wait's typed condition (`on.until`: Shepherdr at or after a
commit installed, another task done, a project's answer to a request) is re-checked by the news pass, and its worker is
woken once, with what changed, when it holds; a late ping re-checks first and, with its Assistant idle or gone, goes once
more under the same mark.

The live evidence (the stall sweep, Dec 2-5): "Fix the uninstall call flood" waited on a Shepherdr fix being installed,
with the wait only in chat; late pings repeated without re-checking anything, and its review restarted 5 h 40 m later
only after Assistants passed messages by hand. A throwaway news file, held list, store and git repo; hc is never run."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)
from test_task_needs import AcceptCommandNews  # noqa: E402

IDLE = {"state": "live", "status": {"state": "done"}, "turn": 3, "labels": {"shepherdr.space": "sp1"}}
WORKING = {"state": "live", "status": {"state": "working"}, "turn": 3, "labels": {"shepherdr.space": "sp1"}}
WAIT = "a1b2c3d4e5f60718"


def git(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout.strip()


class Conditions(unittest.TestCase):
    """The condition's words, as the commands take them."""

    def test_parse(self):
        import shepherdr_task.wait_record as wr
        self.assertEqual(wr.parse_until("install:ABCDEF1"), {"kind": "install", "ref": "abcdef1"})
        self.assertEqual(wr.parse_until("task:shep-12", by="worker"), {"kind": "task", "ref": "SHEP-12", "by": "worker"})
        self.assertEqual(wr.parse_until("request:globerush/r-17"), {"kind": "request", "ref": "globerush/r-17"})
        for bad in ("install:xyz", "task:12", "request:only", "deploy:abc1234", ""):
            with self.assertRaises(ValueError, msg=bad):
                wr.parse_until(bad)

    def test_whose_step_it_is_follows_its_kind(self):
        import shepherdr_task.wait_record as wr
        w = {"id": WAIT}
        wr.waits_on(w, "shepherdr", "", 5, until=wr.parse_until("install:abcdef1"))
        self.assertEqual((w["on"]["whose"], w["on"]["what"], w["on"]["until"]["at"]), ("shepherdr", "Shepherdr at or after abcdef1 installed", 5))
        self.assertEqual(w["on"]["until"]["deadline"], 5 + wr.UNTIL_LATE_MS)
        with self.assertRaises(ValueError):
            wr.waits_on(w, "task", "x", until=wr.parse_until("install:abcdef1"))


class CarriedToTheNextWait(unittest.TestCase):
    """A worker told to wait answers and rests again: a new wait, which keeps the condition (the old one's lived only in
    chat and was lost)."""

    def test_its_worker_rests_again_and_the_condition_stays(self):
        import shepherdr_task.wait_record as wr
        t = {"state": "running", "wait": {"id": WAIT, "gen": 1, "kind": "reply", "why": "Merge?", "mark": "words:merge?",
                                          "first": 1, "deadline": 2}}
        wr.settle_answered(t["wait"], "answered", 10)
        wr.waits_on(t["wait"], "shepherdr", "the uninstall fix installed", 10, until=wr.parse_until("install:abcdef1"))
        v = {"status": "needs", "needs": "reply", "why": "Holding until the fix is installed"}
        changed, _ = wr.track(t, v, [], wrote=lambda at: {"from": "asst-1", "words": f'<shepherdr-answer wait="{WAIT}">'})
        self.assertTrue(changed)
        self.assertNotEqual(t["wait"]["id"], WAIT, "a new wait")
        self.assertEqual(t["wait"]["on"]["until"]["ref"], "abcdef1", "the same condition, kept")
        self.assertEqual(t["wait"]["on"]["whose"], "shepherdr")
        # once it held, the next wait is about something else
        wr.clear_until(t["wait"], 20, "installed", "tok")
        self.assertIsNone(wr.carry_until(t["wait"]))


class WakesWhenItClears(unittest.TestCase):
    """The news pass, end to end on a throwaway store: nothing while the condition doesn't hold; once it does, one held
    answer for its worker, under the wait's id, and never a second."""
    setUp = AcceptCommandNews.setUp

    def begin(self, until):
        import shepherdr_task.wait_record as wr
        from shepherdr_task.base import now
        self.news.news_pass({})  # a first look
        self.task.update(state="running", merged=False, agents=[{"address": "t1", "at": 1, "parent": "asst-1"}])
        self.task["wait"] = {"id": WAIT, "gen": 1, "kind": "reply", "why": "Merge?", "mark": "words:merge?",
                             "first": now() - 60_000, "deadline": now() - 1}
        wr.settle_answered(self.task["wait"], "answered", now() - 30_000)
        wr.waits_on(self.task["wait"], wr.UNTIL_KINDS[until.split(":")[0]], "", now() - 30_000, until=wr.parse_until(until))

    def tick(self):
        import shepherdr_task.wait_record as wr
        v = {"status": "needs", "needs": "reply", "why": "Holding until it's there"}
        m = self.mock.patch.object
        with m(self.news, "live_agents", return_value=[]), m(self.news, "task_agents", return_value=([], [])), \
                m(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), m(wr, "track", lambda *a, **k: (False, None)):
            self.news.news_pass({})

    def held(self):
        try:
            with open(self.news.HELD) as f:
                held = json.load(f)
        except OSError:
            return []
        return [x for x in held.get("t1") or [] if f'wait="{WAIT}"' in x["text"]]

    def installed(self, build, source):
        with open(os.path.join(self.share, "installed.json"), "w") as f:
            json.dump({"build": build, "source": source}, f)

    def test_an_install_condition_wakes_on_install(self):
        import shepherdr_task.wait_until as wu
        repo = tempfile.mkdtemp(dir=self.tmp)
        git(repo, "init", "-q")
        for n in ("before", "the fix", "after"):
            git(repo, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", n)
        before, fix, after = git(repo, "rev-list", "--reverse", "HEAD").split()
        self.share = tempfile.mkdtemp(dir=self.tmp)
        p = self.mock.patch.object(wu, "SHARE", self.share)
        p.start()
        self.addCleanup(p.stop)
        self.installed(before, repo)
        self.begin(f"install:{fix}")
        self.tick()
        self.assertEqual(self.held(), [], "not installed yet: nothing")
        u = self.task["wait"]["on"]["until"]
        self.assertIn(f"still before {fix[:12]}", u["seen"])
        self.assertTrue(u["checked"])
        self.installed(after, repo)   # the install step installed main past the fix
        self.tick()
        held = self.held()
        self.assertEqual(len(held), 1, "woken once")
        self.assertIn("What you waited for happened: Shepherdr at or after", held[0]["text"])
        self.assertIn(f"Shepherdr {after[:12]} is installed", held[0]["text"])
        self.assertEqual((held[0]["gate"], held[0]["token"]), (WAIT, u["cleared"]["token"]))
        self.tick()
        self.assertEqual(len(self.held()), 1, "never a second time")
        # the gate: it goes once the list holds this clearing, and an unsaved one never goes
        import shepherdr_task.answer_first as af
        with self.mock.patch.object(af, "_task", lambda key: self.task):
            self.assertIsNone(af.unsaved(held[0]))
            self.task["wait"]["on"]["until"].pop("cleared")
            self.assertEqual(af.unsaved(held[0]), "drop")

    def test_a_task_condition_wakes_on_done(self):
        import shepherdr_task.store as store
        other = {"folder": "/o", "prefix": "OTH", "tasks": [{"id": 7, "title": "Install the fix", "state": "running"}]}
        lists = {"/o.json": other}
        for name, value in (("store_files", lambda folder=None: list(lists)), ("read_list", lambda p: lists.get(p))):
            p = self.mock.patch.object(store, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.begin("task:OTH-7")
        self.tick()
        self.assertEqual(self.held(), [])
        self.assertIn('"Install the fix" is still running', self.task["wait"]["on"]["until"]["seen"])
        other["tasks"][0].update(state="done")
        self.tick()
        held = self.held()
        self.assertEqual(len(held), 1)
        self.assertIn('"Install the fix" is done', held[0]["text"])
        self.tick()
        self.assertEqual(len(self.held()), 1)

    def test_a_request_condition_wakes_on_its_answer(self):
        import shepherdr_task.wait_until as wu
        p = self.mock.patch.object(wu, "answers_path", lambda: os.path.join(self.tmp, "answers.json"))
        p.start()
        self.addCleanup(p.stop)
        self.begin("request:shop/r-17")
        self.tick()
        self.assertEqual(self.held(), [])
        wu.received(wu.marked("r-16", "another request's answer"))
        self.tick()
        self.assertEqual(self.held(), [])
        wu.received(wu.marked("r-17", "the endpoint is live"))
        self.tick()
        held = self.held()
        self.assertEqual(len(held), 1)
        self.assertIn("project shop answered request r-17: the endpoint is live", held[0]["text"])

    def test_a_workers_own_ask_until_is_answered_by_it(self):
        import shepherdr_task.wait_record as wr
        import shepherdr_task.store as store
        other = {"folder": "/o", "prefix": "OTH", "tasks": [{"id": 7, "title": "Install the fix", "state": "done"}]}
        for name, value in (("store_files", lambda folder=None: ["/o.json"]), ("read_list", lambda p: other)):
            p = self.mock.patch.object(store, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.news.news_pass({})
        self.task.update(state="running", merged=False, agents=[{"address": "t1", "at": 1, "parent": "asst-1"}])
        ask = {"id": WAIT, "q": "Waiting for the install fix task", "at": 1}
        wr.new_ask(self.task, ask)
        wr.open_typed(self.task, ask)
        wr.waits_on(self.task["wait"], "task", ask["q"], 1, until=wr.parse_until("task:OTH-7"))
        self.tick()
        self.assertEqual(len(self.held()), 1)
        self.assertTrue(wr.answered(self.task["wait"]), "its wait answered by the condition")
        self.assertEqual(self.task["ask"]["outcome"]["how"], "answered")


class LateRetriesOnceToAnIdleOwner(unittest.TestCase):
    """A late wait's ping told once; a Late after later, its Assistant idle (or gone), the same line once more under the
    same mark, kept on the wait; never a third time; an Assistant at work gets none."""
    setUp = AcceptCommandNews.setUp

    def begin(self):
        from shepherdr_task.base import now
        self.news.news_pass({})
        self.task.update(state="running", merged=False, agents=[{"address": "t1", "at": 1, "parent": "asst-1"}])
        self.task["wait"] = {"id": WAIT, "gen": 1, "kind": "reply", "why": "Merge?", "mark": "words:merge?",
                             "first": now() - 600_000, "deadline": now() - 1}
        self.hc = {"asst-1": IDLE}

    def tick(self):
        import shepherdr_task.wait_record as wr
        v = {"status": "needs", "needs": "reply", "why": "Merge?"}
        m = self.mock.patch.object
        with m(self.news, "live_agents", return_value=[]), m(self.news, "task_agents", return_value=([], [])), \
                m(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), m(wr, "track", lambda *a, **k: (False, None)), \
                m(self.news, "coordinator_in", lambda space: "asst-1" if space == "sp1" else None), \
                m(self.news, "hc_json", lambda *a: self.hc.get(a[1]) if len(a) > 1 and a[0] == "get" else {}), \
                m(self.news, "typing", lambda address, k=None, there=None: None):
            self.sent.clear()
            self.news.news_pass({})
        return [x for _, text in self.sent for x in text.split("\n") if 'event="stalled"' in x]

    def later(self):
        self.task["wait"]["late"]["told"] -= 10 * 60_000   # a Late after (5 minutes) and more since it went

    def test_late_ping_with_an_idle_owner_retries_once_by_id(self):
        self.begin()
        first = self.tick()
        self.assertEqual(len(first), 1, "told once, late")
        self.assertEqual(self.task["wait"]["late"]["mark"], f"late-wait:{WAIT}:1")
        self.assertEqual(self.tick(), [], "not again before a Late after went by")
        self.later()
        again = self.tick()
        self.assertEqual(len(again), 1, "its Assistant idle: the same line once more")
        self.assertIn("sent again, once", again[0])
        self.assertIn("idle at its prompt", again[0])
        late = self.task["wait"]["late"]
        self.assertEqual((late["owner"], bool(late.get("retry"))), ("idle", True), "kept on the wait, shown")
        self.later()
        self.assertEqual(self.tick(), [], "once only")
        self.assertEqual(self.task["wait"]["id"], WAIT, "the same wait, under the same id")

    def test_an_assistant_at_work_gets_none_and_a_gone_one_does(self):
        self.begin()
        self.tick()
        self.hc = {"asst-1": WORKING}
        self.later()
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.task["wait"]["late"]["owner"], "working")
        self.hc = {"asst-1": {"state": "ended"}}
        again = self.tick()
        self.assertEqual(len(again), 1)
        self.assertIn("was not running", again[0])

    def test_a_late_condition_says_what_was_checked(self):
        import shepherdr_task.wait_record as wr
        import shepherdr_task.wait_until as wu
        from shepherdr_task.base import now
        self.begin()
        share = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(share, "installed.json"), "w") as f:
            json.dump({"build": "1234567890ab"}, f)
        p = self.mock.patch.object(wu, "SHARE", share)
        p.start()
        self.addCleanup(p.stop)
        wr.settle_answered(self.task["wait"], "answered", now() - 7_200_000)
        wr.waits_on(self.task["wait"], "shepherdr", "", now() - 7_200_000, until=wr.parse_until("install:abcdef1"))
        told = self.tick()
        self.assertEqual(len(told), 1, "answered, yet late by its condition's own deadline")
        self.assertIn("waits until Shepherdr at or after abcdef1 installed, Shepherdr's install's step, for 2h", told[0])
        self.assertIn("the installed build can't be told (installed: 1234567890ab)", told[0])


if __name__ == "__main__":
    unittest.main()
