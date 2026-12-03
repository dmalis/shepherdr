"""A busy task list: ask, answer and alert wait their turn, never refuse (layer 5, docs/specs/layers/5-the-task-store.md,
"Waiting its turn"; feedback 773e63ec31, 264a7a4466).

An agent's ask, answer or alert waits for the list's lock up to about a minute (kept_writes.TURN_WAIT), backing off with
jitter (durable.Lock). Still busy then, the write is kept on disk (kept_writes) and the caller is told "kept": the kept
write is done once the list frees, by its own process or, if that died, by the scheduler's next tick, and only once.
And the list is held no longer than its write needs: a status line reads its agents with the list let go.

A real task list on disk and the real held list; only hc is faked (test_answer_first's harness, reused by attribute).
The lock's own clock is faked (FakeClock), so a minute's wait runs at once."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import contextlib
import fcntl
import io
import json
import multiprocessing
import os
import shutil
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

import test_answer_first  # noqa: E402  (its class reused below, never imported by name: its tests would run here too)
import test_task_schedules  # noqa: E402

WAIT = test_answer_first.WAIT


class FakeClock:
    """durable.Lock's clock and sleep: each sleep moves the clock on at once. The list's holder lets go once the clock
    reaches `release_at` (None: never)."""

    def __init__(self, held, release_at=None):
        from shepherdr_task import durable
        self.durable, self.held, self.release_at, self.t, self.slept = durable, held, release_at, 0.0, []

    def monotonic(self):
        return self.t

    def sleep(self, dt):
        self.slept.append(dt)
        self.t += dt
        if self.held is not None and self.release_at is not None and self.t >= self.release_at:
            fcntl.flock(self.held, fcntl.LOCK_UN)
            self.held = None

    def __enter__(self):
        self._p = [mock.patch.object(self.durable, "monotonic", self.monotonic),
                   mock.patch.object(self.durable, "sleep", self.sleep)]
        for p in self._p:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self._p:
            p.stop()


class Busy(unittest.TestCase):
    _a = test_answer_first.AnAnswerReachesTheWorkerFirst
    run_cmd, add, task, edit, say, open_review_wait, turn_ends, key = \
        _a.run_cmd, _a.add, _a.task, _a.edit, _a.say, _a.open_review_wait, _a.turn_ends, _a.key
    del _a
    hold_list = test_task_schedules.DoubleStart.hold_list

    def setUp(self):
        test_answer_first.AnAnswerReachesTheWorkerFirst.setUp(self)
        from shepherdr_task import kept_writes
        self.kept_writes, self.started = kept_writes, []
        for p in (mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}),
                  # the kept write's own process, started detached: here it is only recorded, and run by the test
                  mock.patch.object(kept_writes, "start", lambda rid, env=None: self.started.append(rid))):
            p.start()
            self.addCleanup(p.stop)

    def worker(self, ref=None):
        """The caller is the task's own worker (its terminal's labels)."""
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.me = {"shepherdr.task": s.key(s.find(ref or self.ref)), "shepherdr.role": "worker"}

    def no_wait(self):
        """Its open review wait gone: the worker asks a question of its own."""
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            for k in ("ask", "wait"):
                t.pop(k, None)
            s.dirty = True

    def ask(self, q="Rename the flag or keep it?", ref=None):
        """`shepherdr-task ask`, as the CLI runs it (kept_writes.run)."""
        return json.loads(self.say(lambda a: self.kept_writes.run("ask", a), question=q, choice=None, json=True,
                                   id=ref or self.ref))

    def answer(self, text="", **kw):
        """`shepherdr-task answer`, as the CLI runs it."""
        return self.say(lambda a: self.kept_writes.run("answer", a), text=text, **kw)

    def records(self):
        d = self.kept_writes.kept_dir()
        return sorted(n for n in os.listdir(d)) if os.path.isdir(d) else []

    # ---- it waits its turn ------------------------------------------------------------------------------------------

    def test_an_ask_waits_out_a_long_holder_and_lands(self):
        """The repro: a status save or the scheduler held the list past ask's old 5 s, and ask said "busy, try again".
        Now it waits its turn, up to about a minute."""
        self.no_wait()
        self.worker()
        with FakeClock(self.hold_list(), release_at=45) as clock:
            said = self.ask()
        self.assertGreaterEqual(clock.t, 45, "it waited for the holder")
        self.assertNotIn("queued", said)
        self.assertEqual(self.task(self.ref)["ask"]["id"], said["wait"])
        self.assertEqual((self.records(), self.started), ([], []), "nothing kept: it landed")

    def test_the_wait_backs_off_with_jitter_and_ends_on_time(self):
        self.no_wait()
        self.worker()
        with FakeClock(self.hold_list()) as clock:
            self.ask()
        self.assertTrue(55 <= clock.t <= 61, clock.t)
        self.assertLess(clock.slept[0], 0.2, "a short first try: most holds are short")
        self.assertLessEqual(max(clock.slept), 2.0, "never sleeps long past a let go")
        self.assertGreater(len(set(round(x, 6) for x in clock.slept[5:15])), 1, "jittered: two waiters don't move in step")

    # ---- kept past the wait, done once ---------------------------------------------------------------------------

    def test_a_holder_past_the_wait_keeps_the_ask_and_it_lands_once(self):
        self.no_wait()
        self.worker()
        held = self.hold_list()
        out = io.StringIO()
        with FakeClock(held), contextlib.redirect_stdout(out):
            self.kept_writes.run("ask", argparse.Namespace(folder=self.folder, json=False, id=self.ref,
                                                           question="Rename the flag or keep it?", choice=None))
        words = out.getvalue()
        self.assertNotIn("busy, try again", words)
        self.assertIn("kept your question", words)
        self.assertIn("Nothing to rerun", words)
        self.assertNotIn("ask", self.task(self.ref), "not on the list while it's held")
        [rid] = self.started
        self.assertEqual(len(self.records()), 1, "on disk before it said kept")
        wid = words.split("(wait ")[1].split(")")[0]
        fcntl.flock(held, fcntl.LOCK_UN)
        record = self.record_text(rid)
        self.kept_writes.replay(rid)
        t = self.task(self.ref)
        self.assertEqual((t["ask"]["id"], t["ask"]["q"]), (wid, "Rename the flag or keep it?"),
                         "the wait id it was told is the one asked")
        self.assertEqual(self.records(), [], "let go once done")
        # a crash after its save, before its record was let go: done again, it is still the one ask
        self.put_back(rid, record)
        self.kept_writes.replay(rid)
        t = self.task(self.ref)
        self.assertEqual(t["ask"]["id"], wid)
        self.assertNotEqual((t["ask"].get("prev") or {}).get("id"), wid, "never replaced by itself")
        self.assertEqual(self.records(), [])

    def test_two_kept_writes_land_at_once(self):
        """Two workers' asks, both kept while the list was held, done by their two processes at once: both land."""
        self.no_wait()
        with mock.patch.dict(os.environ):
            os.environ.pop("HC_TERMINAL_ID")   # added by the person
            other = self.add("Second", here=True)["ref"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(other).update(state="running", started=1, agents=[{"address": "t2", "agent": "claude", "at": 1}])
            s.dirty = True
        held = self.hold_list()
        with FakeClock(held):
            self.worker()
            first = self.ask("First question?")
            self.worker(other)
            second = self.ask("Second question?", ref=other)
        self.assertTrue(first["queued"] and second["queued"])
        fcntl.flock(held, fcntl.LOCK_UN)
        mes = [{"shepherdr.task": self.key(), "shepherdr.role": "worker"}, dict(self.me)]
        ctx = multiprocessing.get_context("fork")
        ps = [ctx.Process(target=self._replay_as, args=(rid, me)) for rid, me in zip(self.started, mes)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(60)
            self.assertEqual(p.exitcode, 0)
        self.assertEqual(self.task(self.ref)["ask"]["id"], first["wait"])
        self.assertEqual(self.task(other)["ask"]["id"], second["wait"])
        self.assertEqual(self.records(), [])

    def _replay_as(self, rid, me):
        self.me = me
        with open(os.devnull, "w") as null, contextlib.redirect_stdout(null):
            self.kept_writes.replay(rid)

    def test_an_answer_kept_goes_to_its_worker_once(self):
        """The Assistant's answer, kept while the list was held: its worker gets it once the list frees, and once."""
        held = self.hold_list()
        with FakeClock(held):
            said = self.answer("Fix 1 and 2.")
        self.assertIn("kept your answer", said)
        self.assertNotIn("busy, try again", said)
        [rid] = self.started
        fcntl.flock(held, fcntl.LOCK_UN)
        record = self.record_text(rid)
        self.kept_writes.replay(rid)
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1)
        self.assertTrue(self.w.got[0].startswith(f'<shepherdr-answer task="{self.ref}" wait="{WAIT}">Fix 1 and 2.'))
        self.put_back(rid, record)
        self.kept_writes.replay(rid)
        self.turn_ends()
        self.assertEqual(len(self.w.got), 1, "never twice")

    def test_a_kept_write_whose_process_died_is_done_by_the_next_tick(self):
        self.no_wait()
        self.worker()
        held = self.hold_list()
        with FakeClock(held):
            said = self.ask()
        [rid] = self.started
        fcntl.flock(held, fcntl.LOCK_UN)
        self.kept_writes.sweep_pass({})
        self.assertEqual(self.started, [rid], "a fresh record is its own process's to claim first")
        # its own process never ran (a reboot): the tick's pass starts it again, and only it
        with mock.patch.object(self.kept_writes, "SWEEP_AFTER", 0):
            self.kept_writes.sweep_pass({})
            self.assertEqual(self.started, [rid, rid])
            self.kept_writes.replay(rid)
            self.assertEqual(self.task(self.ref)["ask"]["id"], said["wait"])
            self.kept_writes.sweep_pass({})
        self.assertEqual(self.started, [rid, rid], "nothing left to start")

    def test_a_kept_write_its_process_is_doing_now_is_left_to_it(self):
        self.no_wait()
        self.worker()
        held = self.hold_list()
        with FakeClock(held):
            self.ask()
        [rid] = self.started
        claimed = self.kept_writes.claim(rid)   # its own process at work on it (this one, alive)
        self.assertTrue(claimed)
        self.kept_writes.sweep_pass({})
        self.assertEqual(self.started, [rid], "a live claim is never started twice")
        self.assertFalse(self.kept_writes.claim(rid), "nor claimed twice")

    def test_the_persons_command_is_refused_after_a_shorter_wait_and_nothing_kept(self):
        """The app stops a command at 30 s, and the person sees a refusal and can try again: no agent's terminal, no
        record, the old words."""
        os.environ.pop("HC_TERMINAL_ID")
        self.me = {}
        held = self.hold_list()
        with FakeClock(held) as clock, self.assertRaises(self.Fail) as e:
            self.answer("Fix 1 and 2.")
        self.assertTrue(str(e.exception).startswith("Not saved: busy, try again."), e.exception)
        self.assertLessEqual(clock.t, 25, "inside the app's 30 s")
        self.assertEqual((self.records(), self.started), ([], []))

    def record_text(self, rid):
        with open(os.path.join(self.kept_writes.kept_dir(), f"{rid}.json")) as f:
            return f.read()

    def put_back(self, rid, text):
        with open(os.path.join(self.kept_writes.kept_dir(), f"{rid}.json"), "w") as f:
            f.write(text)

    # ---- the list is held only as long as its write needs ----------------------------------------------------------

    def lock_free_now(self):
        """Whether the list's lock is free this moment (another open file: flock refuses this process's own too)."""
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            path = self.store_mod.lock_path(s.path)
        with open(path, "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            fcntl.flock(f, fcntl.LOCK_UN)
            return True

    def test_the_ticks_stopped_pass_reads_terminals_with_the_list_let_go(self):
        """The other holder found live: the scheduler's round read every Working task's terminals (hc ls, ~3 s each)
        inside the list's lock, holding a list of a dozen Working tasks about a minute."""
        from shepherdr_task import tick
        free = []

        def looked(key):
            free.append(self.lock_free_now())
            return []

        with mock.patch.object(tick, "live_agents", looked):
            tick.stopped_pass({})
        self.assertTrue(free, "it read the Working task's terminals")
        self.assertNotIn(False, free, "never with the list held")

    def test_a_status_reads_its_agents_with_the_list_let_go(self):
        """The holder found live (2026-12-03): every status line held the list ~6 s, reading herdr-core's terminals
        (hc ls, ~3 s each, twice) inside the lock, past ask's old 5 s. Its reads now come with the list let go."""
        self.worker()
        held_during = []

        def looked(key):
            with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
                path = self.store_mod.lock_path(s.path)
            with open(path, "a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f, fcntl.LOCK_UN)
                    held_during.append(False)
                except BlockingIOError:
                    held_during.append(True)
            return []

        with mock.patch.object(self.commands, "live_agents", looked), \
                mock.patch("shepherdr_task.output.live_helpers", lambda key: looked(key)):
            said = self.run_cmd(self.commands.cmd_status, id=self.ref, text="Fixing it", done=40, left="10m")
        self.assertEqual(said["progress"]["text"], "Fixing it")
        self.assertEqual(self.task(self.ref)["progress"]["text"], "Fixing it")
        self.assertTrue(held_during, "it read its agents")
        self.assertNotIn(True, held_during, "never with the list held")


if __name__ == "__main__":
    unittest.main()
