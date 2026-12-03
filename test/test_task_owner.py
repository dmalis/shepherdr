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
from shepherdr_task import owner, scheduler, store, task_changes, task_store  # noqa: E402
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
        for name, value in (("SERVING", None), ("_woken", False)):   # what one test's owner leaves never reaches the next
            p = mock.patch.object(owner, name, value)
            p.start()
            self.addCleanup(p.stop)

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

    def test_a_read_with_the_owner_down_starts_it_in_the_background_once(self):
        """The wiring: the start is a detached `scheduler --ensure`, never run inside the read (it would hold it)."""
        self.switch(True)
        started = []
        with mock.patch.object(scheduler, "ensure_scheduler", side_effect=AssertionError("started inside the read")), \
                mock.patch.object(owner.subprocess, "Popen", lambda argv, **kw: started.append((argv, kw))), \
                mock.patch.object(owner, "_woken", False):
            self.assertEqual(len(task_store.tasks()), 3)
            task_store.tasks()
        self.assertEqual(len(started), 1)
        argv, kw = started[0]
        self.assertEqual(argv[-2:], ["scheduler", "--ensure"])
        self.assertTrue(kw["start_new_session"])
        self.assertEqual({kw[k] for k in ("stdin", "stdout", "stderr")}, {owner.subprocess.DEVNULL})

    def test_a_start_that_cant_be_launched_never_fails_the_read(self):
        self.switch(True)
        with mock.patch.object(owner.subprocess, "Popen", side_effect=OSError(2, "gone")), \
                mock.patch.object(owner, "_woken", False):
            self.assertEqual(len(task_store.tasks()), 3)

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

    def test_while_fenced_no_save_sets_a_task_aside(self):
        """The fence holds the layout: the rollback's own writes (its update's record) never make a new archive."""
        with mock.patch.object(store, "ARCHIVE_READY", True), mock.patch.object(store, "plugin_opted_in", lambda n: True):
            self.assertTrue(store.archive_on())
            owner.fence("rolling back")
            self.assertFalse(store.archive_on())
            owner.unfence()
            self.assertTrue(store.archive_on())


class Timer(Scratch):
    """What the per-minute timer runs: `scheduler --ensure` with SHEPHERDR_OWNER_TIMER=1, which starts nothing with
    the switch off (the timer is behind it) and is `--ensure` with it on."""

    def run_ensure(self, timer):
        from shepherdr_task import automations
        asked = []
        args = types.SimpleNamespace(ensure=True, json=True, once=False)
        env = {"SHEPHERDR_OWNER_TIMER": "1"} if timer else {}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(open(os.devnull, "w")), \
                mock.patch.object(automations, "ensure_scheduler",
                                  lambda **kw: asked.append(1) or {"running": True, "note": "ok"}):
            automations.cmd_scheduler(args)
        return asked

    def test_with_the_switch_off_the_timer_starts_nothing(self):
        self.assertEqual(self.run_ensure(timer=True), [])

    def test_with_the_switch_on_the_timer_ensures_the_owner(self):
        self.switch(True)
        self.assertEqual(self.run_ensure(timer=True), [1])

    def test_without_the_timer_ensure_is_as_before(self):
        self.assertEqual(self.run_ensure(timer=False), [1])


HC = None if os.environ.get("SHEPHERDR_REAL_CORE") != "1" else __import__("shutil").which("hc")


@unittest.skipUnless(HC, "a real throwaway herdr-core: SHEPHERDR_REAL_CORE=1")
class OwnerComesBack(unittest.TestCase):
    """rebuild.md's proof, on a real throwaway herdr-core with the switch on: the owner killed (herdr-core's --keep
    leaves a shell), then the timer's command, as the unit runs it, brings it back; with the fence up it doesn't."""

    def setUp(self):
        import harness
        self.th = harness.Throwaway(name="own", real_core=True, settings={"plugins_on": ["task-owner"]})
        self.addCleanup(self.th.close)
        self.assertEqual(self.th.hc("server", "start").returncode, 0)

    def timer(self):
        import subprocess
        return subprocess.run([sys.executable, os.path.join(ROOT, "test", "flow", "ht.py"), ROOT, "scheduler", "--ensure",
                               "--json"], env=self.th.env(SHEPHERDR_OWNER_TIMER="1"), capture_output=True, text=True,
                              timeout=60)

    def owner_pid(self, wait=30, other=None):
        """The pid answering on the owner's socket, waited for (a pid other than `other`), else None."""
        end = time.time() + wait
        while time.time() < end:
            with mock.patch.object(store, "STORE", self.th.store):
                with contextlib.suppress(owner.Down):
                    pid = owner.call("/v1/health")["pid"]
                    if pid != other:
                        return pid
            time.sleep(0.5)
        return None

    def test_the_owner_killed_comes_back_by_the_timer(self):
        r = self.timer()
        self.assertEqual(r.returncode, 0, r.stderr)
        first = self.owner_pid()
        self.assertIsNotNone(first, "the timer started the owner")
        os.kill(first, 9)
        back, said = None, []
        for _ in range(10):     # the timer's next runs (a minute apart on a machine): herdr-core shows the shell soon
            r = self.timer()
            self.assertEqual(r.returncode, 0, r.stderr)
            said.append(r.stdout.strip())
            back = self.owner_pid(wait=3, other=first)
            if back:
                break
        self.assertIsNotNone(back, f"the timer brought it back: {said}")

    def test_with_the_fence_up_the_timer_starts_nothing(self):
        self.timer()
        first = self.owner_pid()
        self.assertIsNotNone(first)
        r = subprocess_fence(self.th, "fence")
        self.assertEqual(r.returncode, 0, r.stderr)
        os.kill(first, 9)
        said = []
        for _ in range(6):
            r = self.timer()
            said.append(r.stdout.strip())
            if "rollback" in r.stdout:
                break
            time.sleep(1)
        self.assertIn("rollback", said[-1])
        self.assertIsNone(self.owner_pid(wait=5, other=first), "nothing started it while fenced")
        self.assertEqual(subprocess_fence(self.th, "unfence").returncode, 0)
        self.timer()
        self.assertIsNotNone(self.owner_pid(other=first), "lifted, the timer starts it again")


FENCE_CHILD = r'''
import sys
sys.path.insert(0, sys.argv[1])
from shepherdr_task import owner
owner.fence("rolling back") if sys.argv[2] == "fence" else owner.unfence()
'''


def subprocess_fence(th, what):
    """owner.fence or unfence as the throwaway's own code sees its state folder."""
    import subprocess
    return subprocess.run([sys.executable, "-c", FENCE_CHILD, os.path.join(ROOT, "mods", "tasks", "bin"), what],
                          env=th.env(), capture_output=True, text=True, timeout=30)


class Writes(Scratch):
    """Part 2: change and archive served. A change crosses to the owner by name (task_changes), is saved there under
    its list's lock, and comes back as saved, or refused with words; with the owner down a write is refused, never
    done around it."""

    def progress(self, text="Fixing it"):
        return task_changes.Change("progress", progress={"text": text, "at": 1, "set": 1})

    def on_disk(self, ref):
        return task_store.find(ref, storage=task_store.JsonFiles())

    def test_a_named_change_is_saved_through_the_owner(self):
        self.switch(True)
        srv = self.serve()
        got = task_store.change("SHOP-1", self.progress())
        self.assertEqual(got["progress"]["text"], "Fixing it")
        self.assertEqual(self.on_disk("SHOP-1")["progress"]["text"], "Fixing it")
        self.assertEqual(srv.served, 1)

    def test_a_read_after_a_write_through_the_owner_sees_it(self):
        self.switch(True)
        self.serve()
        task_store.change("SHOP-1", self.progress("Step two"))
        self.assertEqual(task_store.find("SHOP-1")["progress"]["text"], "Step two")

    def test_archive_is_served(self):
        self.switch(True)
        srv = self.serve()
        got = task_store.archive("SHOP-3")
        self.assertEqual(got["archived_by"], "you")
        self.assertTrue(self.on_disk("SHOP-3")["archived"])
        self.assertNotIn("SHOP-3", [t["ref"] for t in task_store.tasks()])
        self.assertEqual(srv.served, 2)

    def test_with_the_switch_off_a_change_writes_the_files_as_before(self):
        srv = self.serve()
        with mock.patch.object(owner, "call", side_effect=AssertionError("asked the owner")):
            task_store.change("SHOP-1", self.progress())
            task_store.change("SHOP-1", lambda t: t.update(note="a plain function, as before"))
        self.assertEqual(self.on_disk("SHOP-1")["note"], "a plain function, as before")
        self.assertEqual(srv.served, 0)

    def test_with_the_owner_down_a_write_is_refused_with_words_and_nothing_changed(self):
        self.switch(True)
        before = self.on_disk("SHOP-1")
        with mock.patch.object(owner, "wake") as wake, self.assertRaises(owner.WriteDown) as e:
            task_store.change("SHOP-1", self.progress())
        self.assertIn("Not saved", str(e.exception))
        self.assertIn("isn't running", str(e.exception))
        self.assertEqual(self.on_disk("SHOP-1"), before)
        wake.assert_called_once()

    def test_only_a_named_change_crosses_to_the_owner(self):
        self.switch(True)
        self.serve()
        with self.assertRaises(Fail) as e:
            task_store.change("SHOP-1", lambda t: t.update(state="done"))
        self.assertIn("named change", str(e.exception))
        self.assertEqual(self.on_disk("SHOP-1")["state"], "running")

    def test_a_refusal_in_a_change_comes_back_with_its_words_and_keeps_nothing(self):
        self.switch(True)
        self.serve()
        with self.assertRaises(Fail) as e:
            task_store.change("SHOP-3", self.progress())   # a To do task: nothing to report
        self.assertIn("isn't being worked on", str(e.exception))
        self.assertNotIn("progress", self.on_disk("SHOP-3"))

    def test_an_unknown_change_is_refused(self):
        with self.assertRaises(Fail) as e:
            task_changes.Change("make-it-done")
        self.assertIn("make-it-done", str(e.exception))
        self.serve()
        with self.assertRaises(Fail) as e:   # and from an older or newer client, by the owner too
            owner.call("/v1/change", body={"id": "SHOP-1", "change": "make-it-done", "args": {}})
        self.assertIn("make-it-done", str(e.exception))

    def test_a_busy_list_is_busy_through_the_owner(self):
        from shepherdr_task import durable
        self.switch(True)
        self.serve()
        path = store.store_files(self.shop)[0]
        with durable.Lock(store.lock_path(path)):
            with self.assertRaises(store.Busy):
                task_store.change("SHOP-1", self.progress(), wait=0.2)
        self.assertNotIn("progress", self.on_disk("SHOP-1"))

    def test_a_save_that_fails_in_the_owner_comes_back_not_saved(self):
        from shepherdr_task import durable
        self.switch(True)
        self.serve()
        with mock.patch.object(store.Store, "commit", side_effect=durable.NotSaved("Not saved: the disk is full.")):
            with self.assertRaises(durable.NotSaved) as e:
                task_store.change("SHOP-1", self.progress())
        self.assertIn("disk is full", str(e.exception))

    def test_an_answer_lost_after_the_change_went_is_not_confirmed(self):
        """The owner took the change but its answer never came: maybe saved, so never said as refused."""
        from shepherdr_task import durable
        self.switch(True)
        self.serve()
        real = owner.answer

        def slow(*a):
            time.sleep(1)
            return real(*a)
        with mock.patch.object(owner, "answer", slow), mock.patch.object(owner, "ANSWER_S", 0.3):
            with self.assertRaises(durable.NotConfirmed) as e:
                task_store.change("SHOP-1", self.progress())
        self.assertIn("show", str(e.exception))
        time.sleep(1)   # the owner's slow answer ends before it closes
        self.assertEqual(self.on_disk("SHOP-1")["progress"]["text"], "Fixing it", "it was saved: not confirmed, not lost")


OWNER_CHILD = """
import sys, time
sys.path.insert(0, sys.argv[1])
from shepherdr_task import owner
srv = owner.serve()
owner.SERVING = srv.memory
print("up", flush=True)
sys.stdin.read()
srv.close()
"""


class Commands(Scratch):
    """status, show and list with the switch on: the list read here without its lock, and every write sent to a real
    owner process (another pid) as a named change; nothing saved here."""

    def setUp(self):
        super().setUp()
        import subprocess
        from shepherdr_task import needs, task_records
        self.switch(True)
        self.child = subprocess.Popen([sys.executable, "-c", OWNER_CHILD, os.path.join(ROOT, "mods", "tasks", "bin")],
                                      env=dict(os.environ, SHEPHERDR_TASK_STORE=self.tasks_dir), stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_child)
        self.assertEqual(self.child.stdout.readline().strip(), "up")
        for p in (mock.patch.object(needs, "own_core_check", lambda: None),
                  mock.patch.object(needs, "live_agents", lambda key: []),
                  mock.patch.object(task_records, "live_agents", lambda key: []),
                  mock.patch.object(task_records, "task_agents", lambda key: ([], [])),
                  mock.patch.object(owner, "wake")):
            p.start()
            self.addCleanup(p.stop)
        self.no_lock = mock.patch.object(store.Store, "take_lock", side_effect=AssertionError("locked the list here"))
        self.no_lock.start()
        self.addCleanup(self.no_lock.stop)
        self.needs, self.records = needs, task_records

    def stop_child(self):
        with contextlib.suppress(Exception):
            self.child.stdin.close()
        self.child.wait(10)
        self.child.stdout.close()

    def run_cmd(self, fn, **kw):
        import argparse
        import io
        args = argparse.Namespace(**{"json": True, "folder": None, "id": None, **kw})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fn(args)
        return json.loads(out.getvalue())

    def on_disk(self, ref):
        return task_store.find(ref, storage=task_store.JsonFiles())

    def test_status_is_saved_by_the_owner(self):
        v = self.run_cmd(self.needs.cmd_status, id="SHOP-1", text="Reading the code", done=10, left="20m")
        self.assertEqual(v["progress"]["text"], "Reading the code")
        self.assertEqual((self.on_disk("SHOP-1")["progress"]["text"], self.on_disk("SHOP-1")["progress"]["done"]),
                         ("Reading the code", 10))

    def test_status_with_the_owner_down_is_refused_and_nothing_kept(self):
        self.stop_child()
        with self.assertRaises(owner.WriteDown):
            self.run_cmd(self.needs.cmd_status, id="SHOP-1", text="Reading the code", done=10, left="20m")
        self.assertNotIn("progress", self.on_disk("SHOP-1"))
        self.assertFalse(os.path.exists(store.progress_dir(store.store_files(self.shop)[0])))

    def test_status_for_a_task_not_at_work_is_refused_with_its_words(self):
        with self.assertRaises(Fail) as e:
            self.run_cmd(self.needs.cmd_status, id="SHOP-3", text="Working", done=None, left=None)
        self.assertIn("isn't being worked on", str(e.exception))

    def test_status_with_a_busy_list_is_kept_aside_as_before(self):
        from shepherdr_task import durable
        path = store.store_files(self.shop)[0]
        with durable.Lock(store.lock_path(path)), mock.patch.object(self.needs, "STATUS_WAIT", 0.3):
            v = self.run_cmd(self.needs.cmd_status, id="SHOP-1", text="Kept aside", done=50, left="5m")
        self.assertTrue(v["queued"])

    def test_show_reads_here_and_sends_a_changed_session_to_the_owner(self):
        from shepherdr_task import sessions
        self.no_lock.stop()
        self.change(self.shop, lambda d: d["tasks"][0].update(agents=[{"address": "t1", "session": "old"}]))
        self.no_lock.start()
        live = [{"address": "t1", "foreground": {"pid": 4242}, "state": "live"}]
        with mock.patch.object(self.records, "live_agents", lambda key: live), \
                mock.patch.object(self.records, "detail", lambda k: k), mock.patch.object(sessions, "detail", lambda k: k), \
                mock.patch.object(sessions, "agent_running", lambda k: True), \
                mock.patch.object(sessions, "session_of", lambda pid: ("new", "/logs/new.jsonl")):
            v = self.run_cmd(self.records.cmd_show, id="SHOP-1")
        self.assertEqual(v["title"], "Fix login")
        a = self.on_disk("SHOP-1")["agents"][0]
        self.assertEqual((a["session"], a["log"]), ("new", "/logs/new.jsonl"))

    def test_list_reads_here_without_the_lock(self):
        v = self.run_cmd(self.records.cmd_list, folder=self.shop, all=False, archived=False)
        self.assertEqual([t["title"] for t in v["tasks"]], ["Fix login", "Next"])


if __name__ == "__main__":
    unittest.main()
