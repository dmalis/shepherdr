"""The owner (layer 5b, docs/specs/layers/5b-the-owner.md), part 1: the local API on a Unix socket in the store's
folder, its reads answered from memory, the client's read-only fallback when it is down, who may connect, and the
owner's start rules (the switch, the rollback's fence, one start admitted at a time). Each test serves a real socket
over a scratch store; nothing here reaches herdr-core (ensure_scheduler's hc is faked)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import contextlib
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import owner, scheduler, store, task_store  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from harness import short_dir  # noqa: E402

SHOP = [{"id": 1, "title": "Fix login", "state": "running"},
        {"id": 2, "title": "Old work", "state": "done", "archived": 5, "archived_by": "you"},
        {"id": 3, "title": "Next", "state": "todo"}]
BLOG = [{"id": 1, "title": "Write post", "state": "ready"}]


def seed(root, name, tasks):
    """A plain folder `name` under root with a task list holding `tasks` -> its folder."""
    folder = os.path.join(root, name)
    os.makedirs(folder)
    with store.Store(store.locate(folder)) as s:
        s.data["tasks"] = json.loads(json.dumps(tasks))
        s.data["next"] = max(t["id"] for t in tasks) + 1
    return folder


class Scratch(unittest.TestCase):
    """A scratch store (its folder short enough for the socket) holding SHOP and BLOG, the switch off."""

    def setUp(self):
        self.root = short_dir("ow")
        top = mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SYNC_TOP": self.root})   # its saves sync up to here only
        top.start()
        self.addCleanup(top.stop)
        self.tasks_dir = os.path.join(self.root, "t")
        p = mock.patch.object(store, "STORE", self.tasks_dir)
        p.start()
        self.addCleanup(p.stop)
        self.shop, self.blog = seed(self.root, "shop", SHOP), seed(self.root, "blog", BLOG)
        self.settings = os.path.join(self.root, "settings.json")
        self.switch(False)
        e = mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": self.settings})
        e.start()
        self.addCleanup(e.stop)
        self.addCleanup(lambda: os.chmod(self.tasks_dir, 0o755))

    def switch(self, on):
        with open(self.settings, "w") as f:
            json.dump({"everywhere": {"plugins_on": ["task-owner"] if on else []}}, f)

    def serve(self, **kw):
        srv = owner.serve(**kw)
        self.addCleanup(srv.close)
        return srv

    def change(self, folder, fn):
        with store.Store(store.locate(folder)) as s:
            fn(s.data)


class Socket(Scratch):
    """The API on its socket: who answers, what it answers, and who may connect."""

    def test_health_names_who_answers(self):
        self.serve()
        got = owner.call("/v1/health")
        self.assertEqual((got["api"], got["pid"]), (1, os.getpid()))

    def test_the_socket_is_in_the_stores_folder_and_its_users_only(self):
        srv = self.serve()
        self.assertEqual(srv.path, os.path.join(self.tasks_dir, ".owner.sock"))
        st = os.stat(srv.path)
        self.assertTrue(stat.S_ISSOCK(st.st_mode))
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)

    def test_tasks_and_find_answer_as_the_files_do(self):
        self.serve()
        files = task_store.JsonFiles()
        self.assertEqual(owner.call("/v1/tasks")["tasks"], task_store.tasks(storage=files))
        self.assertEqual(owner.call("/v1/tasks", {"scope": self.shop, "archived": 1})["tasks"],
                         task_store.tasks(self.shop, storage=files, archived=True))
        self.assertEqual(owner.call("/v1/find", {"id": "SHOP-2"})["task"]["title"], "Old work")
        self.assertIsNone(owner.call("/v1/find", {"id": "SHOP-9"})["task"])

    def test_a_refusal_comes_back_with_its_words_and_the_owner_goes_on(self):
        self.serve()
        with self.assertRaises(Fail) as e:
            owner.call("/v1/find", {"id": "2"})
        self.assertIn("needs its list's key", str(e.exception))
        self.assertEqual(owner.call("/v1/find", {"id": "BLOG-1"})["task"]["state"], "ready")

    def test_a_route_it_doesnt_know_is_down_for_the_client(self):
        """An older owner doesn't know a newer client's route: the client reads the files instead."""
        self.serve()
        with self.assertRaises(owner.Down):
            owner.call("/v1/nothing-here")

    def test_another_unix_user_is_refused(self):
        self.serve(peer=lambda sock: (12345, os.getuid() + 1))
        with self.assertRaises(owner.Refused) as e:
            owner.call("/v1/tasks")
        self.assertIn("another user", str(e.exception))

    def test_a_peer_the_kernel_cant_name_is_refused(self):
        self.serve(peer=lambda sock: None)
        with self.assertRaises(owner.Refused):
            owner.call("/v1/health")

    def test_the_kernel_names_this_user_and_process(self):
        a, b = socket.socketpair(socket.AF_UNIX)
        with a, b:
            self.assertEqual(owner.peer(a), (os.getpid(), os.getuid()))

    def test_a_socket_path_too_long_says_so(self):
        deep = os.path.join(self.root, "x" * 120)
        with self.assertRaises(Fail) as e:
            owner.serve(path=os.path.join(deep, ".owner.sock"))
        self.assertIn("too long", str(e.exception))

    def test_a_socket_left_by_an_earlier_owner_is_replaced(self):
        """The scheduler re-execs itself on a code change: its socket file stays behind, and the next one serves."""
        os.makedirs(self.tasks_dir, exist_ok=True)
        left = socket.socket(socket.AF_UNIX)
        left.bind(os.path.join(self.tasks_dir, ".owner.sock"))
        left.close()
        self.serve()
        self.assertEqual(owner.call("/v1/health")["api"], 1)

    def test_closed_it_answers_no_more_and_leaves_no_socket(self):
        srv = self.serve()
        srv.close()
        self.assertFalse(os.path.exists(srv.path))
        with self.assertRaises(owner.Down):
            owner.call("/v1/health")


class Memory(Scratch):
    """Reads from memory: a list is parsed once and again only when its file changed."""

    def parses(self):
        return mock.patch.object(store, "read_list", wraps=store.read_list)

    def test_a_read_parses_only_a_list_that_changed(self):
        mem = owner.Memory()
        with self.parses() as read:
            self.assertEqual(len(task_store.tasks(storage=mem)), 3)
            self.assertEqual(read.call_count, 2, "each list once")
            task_store.tasks(storage=mem)
            task_store.find("SHOP-1", mem)
            self.assertEqual(read.call_count, 2, "nothing changed: nothing parsed")
            self.change(self.shop, lambda d: d["tasks"][0].update(state="ready"))
            read.reset_mock()
            self.assertEqual(task_store.find("SHOP-1", mem)["state"], "ready")
            self.assertEqual(read.call_count, 1, "only the list that changed")

    def test_memory_reads_what_the_files_read(self):
        mem, files = owner.Memory(), task_store.JsonFiles()
        for archived in (False, True):
            self.assertEqual(task_store.tasks(storage=mem, archived=archived),
                             task_store.tasks(storage=files, archived=archived))
        self.assertEqual(task_store.find("SHOP-2", mem), task_store.find("SHOP-2", files))

    def test_a_list_removed_leaves_memory(self):
        mem = owner.Memory()
        task_store.tasks(storage=mem)
        os.remove(next(p for p in store.store_files() if store.read_list(p).get("prefix") == "BLOG"))
        self.assertEqual({t["ref"] for t in task_store.tasks(storage=mem)}, {"SHOP-1", "SHOP-3"})

    def test_a_reader_changing_what_it_got_changes_nothing_in_memory(self):
        mem = owner.Memory()
        task_store.tasks(storage=mem)[0]["state"] = "done"
        self.assertEqual(task_store.find("SHOP-1", mem)["state"], "running")

    def test_a_big_list_reads_faster_from_memory(self):
        """Layer 5's 200-task, 8 MiB list: the second read parses nothing."""
        big = [{"id": n, "title": f"Run {n}", "state": "done", "prompt": "y" * (42 * 1024)} for n in range(1, 201)]
        seed(self.root, "big", big)
        mem = owner.Memory()
        t0 = time.perf_counter()
        self.assertEqual(len(task_store.tasks(os.path.join(self.root, "big"), storage=mem)), 200)
        first = time.perf_counter() - t0
        with self.parses() as read:
            t0 = time.perf_counter()
            self.assertEqual(task_store.find("BIG-200", mem)["title"], "Run 200")
            again = time.perf_counter() - t0
        self.assertEqual(read.call_count, 0)
        self.assertLess(again, first)


class Client(Scratch):
    """task_store's reads with no storage given: through the owner when the switch is on, the files when it is off or
    the owner is down."""

    def test_with_the_switch_off_reads_never_touch_the_socket(self):
        srv = self.serve()
        with mock.patch.object(owner, "call", side_effect=AssertionError("asked the owner")):
            self.assertEqual(len(task_store.tasks()), 3)
            self.assertEqual(task_store.find("BLOG-1")["title"], "Write post")
        self.assertEqual(srv.served, 0)

    def test_with_the_switch_on_reads_come_from_the_owner(self):
        self.switch(True)
        srv = self.serve()
        self.assertEqual([t["ref"] for t in task_store.tasks(self.shop)], ["SHOP-1", "SHOP-3"])
        self.assertEqual(task_store.find("SHOP-2")["title"], "Old work")
        self.assertEqual(srv.served, 2)

    def test_another_process_of_this_user_reads_through_the_owner(self):
        import subprocess
        self.switch(True)
        srv = self.serve()
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from shepherdr_task import task_store; "
                "print(task_store.find('SHOP-2')['title'])")
        out = subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "mods", "tasks", "bin")],
                             env=dict(os.environ, SHEPHERDR_TASK_STORE=self.tasks_dir), capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(out.stdout.strip(), "Old work", out.stderr)
        self.assertEqual(srv.served, 1)

    def test_a_scope_is_sent_as_a_whole_path(self):
        """The owner runs in another folder: a relative or ~ scope is resolved where it is asked."""
        self.switch(True)
        self.serve()
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        self.assertEqual([t["ref"] for t in task_store.tasks("shop")], ["SHOP-1", "SHOP-3"])

    def test_with_the_owner_down_reads_come_from_the_files(self):
        self.switch(True)
        with mock.patch.object(owner, "wake"):
            self.assertEqual(len(task_store.tasks()), 3)
            self.assertEqual(task_store.find("SHOP-3")["title"], "Next")

    def test_a_read_with_the_owner_down_asks_for_it_once(self):
        self.switch(True)
        asked = []
        with mock.patch.object(scheduler, "ensure_scheduler", lambda quiet=False, want=False: asked.append(1) or {}), \
                mock.patch.object(owner, "_woken", False):
            task_store.tasks()
            task_store.tasks()
        self.assertEqual(asked, [1])

    def test_a_socket_nobody_listens_on_is_down(self):
        self.switch(True)
        dead = socket.socket(socket.AF_UNIX)
        dead.bind(owner.socket_path())
        dead.close()
        t0 = time.monotonic()
        with mock.patch.object(owner, "wake"):
            self.assertEqual(len(task_store.tasks()), 3)
        self.assertLess(time.monotonic() - t0, 2)

    def test_with_the_owner_down_a_read_needs_nothing_writable(self):
        """AGENTS.md's read-only sandbox check: a read with the owner down takes no lock and writes nothing."""
        self.switch(True)
        os.chmod(self.tasks_dir, 0o555)
        with mock.patch.object(owner, "wake"):
            self.assertEqual(task_store.find("SHOP-1")["state"], "running")

    def test_in_the_owner_reads_come_from_its_memory(self):
        self.switch(True)
        srv = self.serve()
        with mock.patch.object(owner, "SERVING", srv.memory), \
                mock.patch.object(owner, "call", side_effect=AssertionError("the owner asked itself")):
            self.assertEqual(len(task_store.tasks()), 3)
        self.assertGreater(srv.memory.parsed, 0)

    def test_a_refusal_through_the_owner_is_the_same_refusal(self):
        self.switch(True)
        self.serve()
        with self.assertRaises(Fail):
            task_store.find("SHOP")


class Keep(Scratch):
    """The scheduler serves the socket while the switch is on, and stops when it goes off."""

    def test_it_serves_only_while_the_switch_is_on(self):
        self.assertIsNone(owner.keep(None))
        self.switch(True)
        srv = owner.keep(None)
        self.addCleanup(lambda: srv and srv.close())
        self.assertEqual(owner.call("/v1/health")["pid"], os.getpid())
        self.assertIs(owner.keep(srv), srv, "kept, not started again")
        self.assertIs(owner.SERVING, srv.memory)
        self.switch(False)
        self.assertIsNone(owner.keep(srv))
        self.assertIsNone(owner.SERVING)
        self.assertFalse(os.path.exists(srv.path))

    def test_a_socket_it_cant_serve_is_said_and_the_scheduler_goes_on(self):
        self.switch(True)
        out = []
        with mock.patch.object(owner, "serve", side_effect=Fail("no room")):
            self.assertIsNone(owner.keep(None, say=out.append))
        self.assertIn("no room", out[0])


class Start(Scratch):
    """ensure_scheduler: with the switch on the owner is wanted wherever Shepherdr is installed; off, today's rule."""

    def ensure(self, running=False):
        calls = []
        k = {"state": "live", "foreground": {"argv": [sys.executable, "x", "scheduler"]}} if running else None
        ok = types.SimpleNamespace(returncode=0, stderr="")
        with mock.patch.object(scheduler, "hc_json", lambda *a: k), \
                mock.patch.object(scheduler, "run", lambda c, **kw: (calls.append(c), ok)[1]), \
                mock.patch.object(scheduler, "store_files", lambda: []), \
                mock.patch("shepherdr_task.home.main_here", lambda: False):
            out = scheduler.ensure_scheduler(quiet=True)
        return out, calls

    def test_with_the_switch_off_the_old_rule_stands(self):
        out, calls = self.ensure()
        self.assertEqual((out["started"], calls), (False, []))
        self.assertIn("Nothing at work here", out["note"])

    def test_with_the_switch_on_the_owner_is_wanted_with_nothing_at_work(self):
        self.switch(True)
        out, calls = self.ensure()
        self.assertTrue(out["started"])
        self.assertEqual(calls[-1][:3], ["hc", "run", "--bg"])

    def test_a_running_owner_is_left_alone(self):
        self.switch(True)
        out, calls = self.ensure(running=True)
        self.assertEqual((out["running"], out["started"], calls), (True, False, []))


class Fence(Scratch):
    """The rollback's fence: while it is up nothing starts the owner, and a start already admitted finishes first."""

    def ensure(self, run):
        with mock.patch.object(scheduler, "hc_json", lambda *a: None), mock.patch.object(scheduler, "run", run), \
                mock.patch("shepherdr_task.home.main_here", lambda: True):
            return scheduler.ensure_scheduler(quiet=True)

    def started(self, calls):
        return lambda c, **kw: (calls.append(c), types.SimpleNamespace(returncode=0, stderr=""))[1]

    def test_with_the_fence_up_nothing_starts_it(self):
        owner.fence("rolling back to ours-3.2.31-4")
        self.assertTrue(owner.fenced())
        calls = []
        for on in (False, True):    # the scheduler before 5b is a writer too: the fence holds either way
            self.switch(on)
            out = self.ensure(self.started(calls))
            self.assertEqual((out["started"], out.get("fenced")), (False, "rolling back to ours-3.2.31-4"))
            self.assertIn("rollback", out["note"])
        self.assertEqual(calls, [])

    def test_lifted_it_starts_again(self):
        owner.fence("x")
        owner.unfence()
        self.assertIsNone(owner.fenced())
        calls = []
        self.assertTrue(self.ensure(self.started(calls))["started"])
        self.assertEqual(len(calls), 1)

    def test_a_start_admitted_before_the_fence_finishes_first(self):
        order, go, inside = [], threading.Event(), threading.Event()

        def slow(c, **kw):
            inside.set()
            go.wait(5)
            order.append("started")
            return types.SimpleNamespace(returncode=0, stderr="")
        t = threading.Thread(target=self.ensure, args=(slow,))
        t.start()
        self.assertTrue(inside.wait(5), "the start was admitted")
        f = threading.Thread(target=lambda: (owner.fence("x"), order.append("fenced")))
        f.start()
        time.sleep(0.3)
        self.assertEqual(order, [], "the fence waits for the admitted start")
        go.set()
        t.join(5)
        f.join(5)
        self.assertEqual(order, ["started", "fenced"])
        calls = []
        self.assertFalse(self.ensure(self.started(calls))["started"])
        self.assertEqual(calls, [])

    def test_the_mark_is_saved_outside_the_store_before_fence_returns(self):
        owner.fence("why")
        with open(os.path.join(self.root, "rollback")) as f:
            self.assertEqual(json.load(f)["why"], "why")
        self.assertFalse(os.path.exists(os.path.join(self.tasks_dir, "rollback")))

    def test_starts_stay_refused_across_the_stores_swap(self):
        """The rollback puts its staged store in place of the live one while the fence is up: the mark stays, and
        nothing starts the owner on the swapped folder (the review's blocker)."""
        owner.fence("rolling back")
        staged = os.path.join(self.root, "t.staged")
        os.makedirs(staged)
        os.rename(self.tasks_dir, os.path.join(self.root, "t.old"))
        os.rename(staged, self.tasks_dir)
        calls = []
        out = self.ensure(self.started(calls))
        self.assertEqual((out["started"], out.get("fenced"), calls), (False, "rolling back", []))

    def test_a_mark_that_cant_be_confirmed_on_disk_raises(self):
        with mock.patch.object(owner.durable, "confirm_dir", side_effect=OSError(5, "Input/output error")):
            with self.assertRaises(OSError):
                owner.fence("why")


if __name__ == "__main__":
    unittest.main()
