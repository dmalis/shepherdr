"""Merged on GitHub means done (dmalis/shepherdr#1120). Two tasks merged on GitHub at 02:32 stayed unfinished for 11
hours, their records still saying checks were running: nothing read GitHub while the recovery hold stood. A merged pull
request now makes its task Done within a minute, whatever its record says, at the next start too, with GitHub's merge
time kept apart from when Shepherdr saw it. Under the recovery hold the merge is read and kept outside the frozen list,
and lands once the hold lifts.

Every test goes through merged_sweep's interface (sweep, held_pass, restart) and GitHub's port in memory (MemoryForge);
only herdr-core's agents (who is at work) and the base's git are faked."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import calendar
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from memory_ports import MemoryForge  # noqa: E402
from shepherdr_task import merged_sweep, tick  # noqa: E402
from shepherdr_task.github_port import GhCli  # noqa: E402

MERGED_AT = "2026-12-04T02:32:45Z"
MERGED_MS = calendar.timegm((2026, 12, 4, 2, 32, 45, 0, 0, 0)) * 1000


class S:
    """One task list: what the sweep reads and writes of it."""

    def __init__(self, tasks, slug="dev-app"):
        self.slug, self.data, self.dirty = slug, {"tasks": tasks}, False
        self.loc = {"folder": "/nowhere", "kind": "folder"}

    def key(self, t):
        return f"{self.slug}#{t['id']}"

    def ref(self, t):
        return f"SD-{t['id']}"

    def name(self, t):
        return t["title"]


def task(n, state="ready", **more):
    """A task whose record still says what it said before the merge: checks running, waiting on them."""
    return {"id": n, "title": f"Task {n}", "state": state, "base": "main", "auto_merge": "checks",
            "pr": {"number": 100 + n, "repo": "o/r", "checks": "running", "wait": "Checks running"}, **more}


def merged(n, head="abc"):
    return {"repo": "o/r", "number": 100 + n, "state": "MERGED", "mergedAt": MERGED_AT, "headRefOid": head,
            "mergeCommit": {"oid": "m" + head}}


class Counting(MemoryForge):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.asked = 0

    def merged(self, repo, numbers):
        self.asked += 1
        return super().merged(repo, numbers)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.at_work = set()   # task ids whose agent is mid-turn
        for p in (
            mock.patch.object(merged_sweep, "LOOKED", os.path.join(self.dir, ".merged-looked.json")),
            mock.patch.object(merged_sweep, "PENDING", os.path.join(self.dir, ".merged-on-github.json")),
            mock.patch.object(merged_sweep, "_STARTED", {"fresh": False, "swept": set()}),
            # herdr-core: which agents are at work; the base's git: nothing to fetch here
            mock.patch.object(tick, "merge_held", lambda s, t: t["id"] in self.at_work),
            mock.patch.object(tick, "watch_main", lambda *a: None),
            mock.patch.object(tick, "update_main", lambda *a: None),
            mock.patch.object(tick, "drop_branch", lambda *a: None),
            mock.patch("shepherdr_task.github.live_agents", lambda *a: []),
            mock.patch("shepherdr_task.github.after_accept", lambda *a: None),
        ):
            p.start()
            self.addCleanup(p.stop)

    def sweep(self, s, forge):
        report = {"done": []}
        merged_sweep.sweep(s, report, forge=forge)
        return report


class DownTime(Base):
    def test_merged_while_down_is_done_at_the_next_start_with_githubs_time(self):
        """The brief's test: its pull request merged while the service was down; at the next start it is Done, with
        GitHub's merge time, apart from when Shepherdr saw it, and no "checks running" left on it."""
        t = task(1)
        s = S([t])
        merged_sweep._STARTED["fresh"] = False
        with open(merged_sweep.LOOKED, "w") as f:
            json.dump({s.slug: int(time.time() * 1000)}, f)   # swept a moment before it went down
        forge = Counting([merged(1)])
        self.assertEqual(self.sweep(s, forge)["done"], [], "within its minute, nothing asked before a start")
        self.assertEqual(forge.asked, 0)
        merged_sweep.restart()
        before = int(time.time() * 1000)
        report = self.sweep(s, forge)
        self.assertEqual(report["done"], [1])
        self.assertEqual(t["state"], "done")
        self.assertEqual(t["merged_at"], MERGED_MS)
        self.assertGreaterEqual(t["merged_seen"], before)
        self.assertEqual(t["merged_head"], "abc")
        self.assertNotIn("checks", t["pr"])
        self.assertNotIn("wait", t["pr"])

    def test_every_minute_without_a_start(self):
        t = task(1)
        s = S([t])
        with open(merged_sweep.LOOKED, "w") as f:
            json.dump({s.slug: int(time.time() * 1000) - merged_sweep.EVERY - 1}, f)
        self.assertEqual(self.sweep(s, Counting([merged(1)]))["done"], [1])


class AnyState(Base):
    def test_whatever_state_its_record_was_in(self):
        tasks = [task(1, "ready", attention="Checks failing: tests"), task(2, "running"), task(3, "failed"),
                 task(4, "todo"), task(5, "queued"), task(6, "running", stopped_by="you")]
        merged_sweep.restart()
        report = self.sweep(S(tasks), MemoryForge([merged(n) for n in range(1, 7)]))
        self.assertEqual(sorted(report["done"]), [1, 2, 3, 4, 5, 6])
        for t in tasks:
            self.assertEqual(t["state"], "done", t["id"])
            self.assertEqual(t["merged_at"], MERGED_MS)
            self.assertNotIn("attention", t)
            self.assertNotIn("stopped_by", t)

    def test_open_or_closed_stays(self):
        open_ = task(1)
        closed = task(2)
        forge = MemoryForge([{"repo": "o/r", "number": 101, "state": "OPEN"}, {"repo": "o/r", "number": 102, "state": "CLOSED"}])
        merged_sweep.restart()
        self.assertEqual(self.sweep(S([open_, closed]), forge)["done"], [])
        self.assertEqual((open_["state"], closed["state"]), ("ready", "ready"))
        self.assertNotIn("merged_at", open_)

    def test_github_not_answering_changes_nothing(self):
        t = task(1)
        forge = MemoryForge([merged(1)])
        forge.limited = True
        merged_sweep.restart()
        self.assertEqual(self.sweep(S([t]), forge)["done"], [])
        self.assertEqual(t["state"], "ready")
        self.assertEqual(t["pr"]["checks"], "running")


class AgentAtWork(Base):
    def test_merge_recorded_at_once_done_once_its_agent_rests(self):
        """The one hold (the Assistant's answer): an agent mid-turn keeps it open; its merge is recorded and its row says
        so, never unfinished work; Done once it rests, its first sighting kept."""
        t = task(1, attention="Checks failing: tests", attention_at=1)
        s = S([t])
        self.at_work.add(1)
        merged_sweep.restart()
        self.assertEqual(self.sweep(s, MemoryForge([merged(1)]))["done"], [])
        self.assertEqual(t["state"], "ready")
        self.assertEqual(t["merged_at"], MERGED_MS)
        self.assertEqual(t["pr"]["wait"], merged_sweep.FINISHING)
        self.assertNotIn("checks", t["pr"])
        self.assertNotIn("attention", t)
        seen = t["merged_seen"]
        self.at_work.clear()
        merged_sweep.restart()
        self.assertEqual(self.sweep(s, MemoryForge([merged(1)]))["done"], [1])
        self.assertEqual(t["state"], "done")
        self.assertEqual(t["merged_seen"], seen)


class RecoveryHold(Base):
    def test_read_under_the_hold_kept_apart_landed_when_it_lifts(self):
        t = task(1)
        path = os.path.join(self.dir, "dev-app.json")
        with open(path, "w") as f:
            json.dump({"slug": "dev-app", "revision": 7, "tasks": [t]}, f)
        with open(path, "rb") as f:
            frozen = f.read()
        merged_sweep.restart()
        report = {}
        merged_sweep.held_pass(report, forge=MemoryForge([merged(1)]), lists=[path])
        self.assertEqual(report["merged_held"], ["dev-app#1"])
        with open(path, "rb") as f:
            self.assertEqual(f.read(), frozen, "the list the reconcile plan froze is never written")
        with open(merged_sweep.PENDING) as f:
            seen = json.load(f)["dev-app"]["1"]["seen"]
        # the hold lifts: the next round lands it, seen when the hold read it, even if GitHub can't be asked now
        quiet = MemoryForge([merged(1)])
        quiet.limited = True
        s = S([t])
        self.assertEqual(self.sweep(s, quiet)["done"], [1])
        self.assertEqual((t["state"], t["merged_at"], t["merged_seen"]), ("done", MERGED_MS, seen))
        with open(merged_sweep.PENDING) as f:
            self.assertEqual(json.load(f), {})


class RealAdapter(unittest.TestCase):
    def test_merged_reads_one_query_per_repo(self):
        calls = []

        def gh(*args):
            calls.append(args)
            return True, json.dumps({"data": {"repository": {
                "p_101": {"state": "MERGED", "mergedAt": MERGED_AT, "headRefOid": "abc", "mergeCommit": {"oid": "m"}},
                "p_102": {"state": "OPEN", "mergedAt": None, "headRefOid": "def", "mergeCommit": None}}}}), ""
        got = GhCli(call=gh).merged("o/r", [102, 101])
        self.assertEqual(got, {101: {"mergedAt": MERGED_AT, "headRefOid": "abc", "mergeCommit": {"oid": "m"}}})
        self.assertEqual(len(calls), 1)
        self.assertIn("p_101: pullRequest(number: 101)", " ".join(calls[0]))

    def test_no_answer_is_none_never_none_merged(self):
        self.assertIsNone(GhCli(call=lambda *a: (False, "", "HTTP 502")).merged("o/r", [1]))
        self.assertIsNone(GhCli(call=lambda *a: (True, '{"errors": [{}]}', "")).merged("o/r", [1]))


if __name__ == "__main__":
    unittest.main()
