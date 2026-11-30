"""dmalis/shepherdr#592: a worker's typed ask is pinned in the question tray while no Assistant runs to answer it (the
Assistant's decision A); once one runs, the row leaves the tray and the ask goes to that Assistant as news. The news
pass's throwaway files and fakes are reused as class attributes (never subclassed or imported by name: their tests would
run here too)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mods", "tasks", "bin"))

import test_shepherdr_task  # noqa: E402  (its news classes reused below, never bound to a name here: it would run here too)


class TrayToNews(unittest.TestCase):
    """dmalis/shepherdr#592, the Assistant's decision A: with no Assistant running, a worker's typed ask is the person's
    in the question tray; once one runs, the row leaves the tray (web/shared/open-questions.ts typedTheirs) and the ask
    goes to that Assistant as news. TypedAskOutlivesOtherWaits' throwaway news file and fakes, reused as class
    attributes (never subclassed: its tests would run here too)."""
    setUp = test_shepherdr_task.AcceptCommandNews.setUp
    tick, asked = test_shepherdr_task.TypedAskOutlivesOtherWaits.tick, test_shepherdr_task.TypedAskOutlivesOtherWaits.asked

    def test_the_ask_reaches_the_assistant_as_news_once_it_runs(self):
        from shepherdr_task.base import now
        import shepherdr_task.wait_record as wr
        self.wrote = None
        self.news.news_pass({})  # a first look
        self.task.update(state="running", merged=False, agents=[{"address": "t1", "at": 1}])
        self.task["ask"] = {"id": "d" * 16, "q": "Keep a tick dequeue?", "at": now() - 60_000, "choices": ["Merges only", "Keep it"]}
        wr.open_typed(self.task, self.task["ask"])
        waiting = {"status": "needs", "needs": "reply", "why": "Keep a tick dequeue?"}
        with self.mock.patch.object(self.news, "coordinator_in", lambda space: None):
            self.assertEqual(self.asked(self.tick(**waiting)), [], "no Assistant running: nothing told, the tray has it")
        # an Assistant runs now: the tray's row goes, and the ask is told to it, its answer command with it
        [line] = self.asked(self.tick(**waiting))
        self.assertEqual([to for to, text in self.sent], ["asst-1"])
        self.assertIn("is waiting: Keep a tick dequeue? · Choices: Merges only / Keep it", line)
        self.assertIn(f'shepherdr-task answer SHEP-4 --wait {"d" * 16}', line)


if __name__ == "__main__":
    unittest.main()
