"""The test harness itself (test/harness.py; docs/develop.md, "The test harness").

- shepherdr-task's throwaway switch (base.not_real, SHEPHERDR_TASK_THROWAWAY; dmalis/shepherdr#479): hc goes through on a
  throwaway HOME only when every other sign says the core is a throwaway one;
- a throwaway Shepherdr runs shepherdr-task's real add and start, nothing patched, only hc faked (#410);
- its folders are short enough for sockets (#330) and gone when it closes; as_person and unguarded;
- RealCore (opt-in: SHEPHERDR_REAL_CORE=1): a real throwaway herdr-core stops and stays stopped (#276)."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)
import harness

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import base  # noqa: E402


class TheSwitch(unittest.TestCase):
    """base.not_real with SHEPHERDR_TASK_THROWAWAY=1, on this run's throwaway HOME."""

    def setUp(self):
        self.run = harness.short_dir("sw")  # the test's own runtime folder
        self.addCleanup(shutil.rmtree, self.run, True)

    def env(self, session="th-x", **more):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "SHEPHERDR_GUARD_", "SHEPHERDR_TASK_THROWAWAY", "XDG_"))}
        e.update({"HC_SESSION": session, "SHEPHERDR_TASK_THROWAWAY": "1", "XDG_RUNTIME_DIR": self.run, **more})
        return mock.patch.dict(os.environ, {k: v for k, v in e.items() if v is not None}, clear=True)

    def why(self, name="hc", session="th-x", **more):
        """shepherdr-task's guard on running `name`: its refusal's words, or None when it would run it."""
        with self.env(session, **more), mock.patch.object(base, "SESSION", session):
            try:
                base.guard([name, "ls"])
            except base.Fail as e:
                return str(e)
            return None

    def test_without_it_a_throwaway_home_is_refused(self):
        with self.env(), mock.patch.object(base, "SESSION", "th-x"):
            os.environ.pop("SHEPHERDR_TASK_THROWAWAY")
            self.assertIn("HOME is", base.not_real())

    def test_a_throwaway_session_goes_through(self):
        self.assertIsNone(self.why("hc"))
        self.assertIsNone(self.why("herdr-core"))
        self.assertIsNone(self.why("hc", HC_SOCKET=os.path.join(self.run, "herdr-core", "th-x.sock")))

    def test_from_its_own_workers_terminal_too(self):
        """A worker the throwaway Shepherdr started carries the guard's marks for that same throwaway session
        (launch.py): its own status and ready go through."""
        self.assertIsNone(self.why("hc", SHEPHERDR_GUARD_SESSION="th-x"))
        self.assertIsNone(self.why("hc", SHEPHERDR_GUARD_LIVE="th-x", HC_TERMINAL_SOCKET=os.path.join(self.run, "herdr-core", "th-x.sock")))

    def test_never_the_live_ones(self):
        for s in ("shepherdr", "default"):
            with self.subTest(s):
                self.assertIn("names the live session", self.why("hc", session=s))

    def test_never_the_accounts_runtime_folder(self):
        """Every session's socket is in the runtime folder: only one of the test's own keeps every session hc can
        name from here (carry-over's old one included: it keeps XDG_RUNTIME_DIR) on a throwaway core."""
        account = f"/run/user/{os.getuid()}"
        for run in (None, account, os.path.join(account, "x"), "/run", "/", "relative", os.path.join(self.run, "missing")):
            with self.subTest(run):
                self.assertIn("XDG_RUNTIME_DIR", self.why("hc", XDG_RUNTIME_DIR=run))
        from shepherdr_task import carry_over
        with self.env():
            self.assertEqual(carry_over.session_env("default").get("XDG_RUNTIME_DIR"), self.run,
                             "carry-over's hc for the old session keeps the runtime folder")

    def test_another_core_than_its_own(self):
        with self.env(HC_SESSION="th-other"), mock.patch.object(base, "SESSION", "th-x"):
            self.assertIn("HC_SESSION is th-other", base.not_real())
        self.assertIn("HC_SOCKET is", self.why("hc", HC_SOCKET="/run/user/1/herdr-core/th-x.sock"))
        self.assertIn("HC_TERMINAL_SOCKET is", self.why("hc", HC_TERMINAL_SOCKET="/run/user/1/herdr-core/th-x.sock"))

    def test_an_app_home_inside_its_runtime_folder_goes_through(self):
        """Feedback 1014d6bb46: test/throwaway.py's service gives its agents a Herdr app home of their own, inside its
        runtime folder; their shepherdr-task (an Assistant's add, a worker's ready) must reach its core."""
        app = os.path.join(self.run, "herdr-app")
        os.makedirs(app)
        self.assertIsNone(self.why("hc", HERDR_APP_HOME=app))
        self.assertIsNone(self.why("hc", HERDR_APP_HOME=os.path.join(self.run, "not-made-yet", "herdr-app")))

    def test_any_other_app_home_is_refused(self):
        """Not the runtime folder itself (its sockets), nothing outside it, no symlink out of it, and never the
        account's real app folder, named or reached by a link."""
        real_app = os.path.join(base.real_home(), ".config", "herdr-app")
        outside = tempfile.mkdtemp(prefix="sw-out")
        self.addCleanup(shutil.rmtree, outside, True)
        to_outside, to_real = os.path.join(self.run, "out"), os.path.join(self.run, "real")
        os.symlink(outside, to_outside)
        os.symlink(real_app, to_real)
        for app in (self.run, outside, real_app, to_outside, os.path.join(to_outside, "herdr-app"), to_real,
                    os.path.join(self.run, "..", os.path.basename(outside))):
            with self.subTest(app):
                self.assertIn("HERDR_APP_HOME is", self.why("hc", HERDR_APP_HOME=app))

    def test_never_in_a_runtime_folder_that_holds_the_real_app_folder(self):
        """A runtime folder around the account's real app folder (the home's .config, say) makes no folder in it
        count as the test's own."""
        with mock.patch.object(base, "real_home", return_value=self.run):
            app = os.path.join(self.run, ".config", "herdr-app-2")
            self.assertIn("HERDR_APP_HOME is", self.why("hc", HERDR_APP_HOME=app))

    def test_a_config_that_pins_one_socket_for_every_session(self):
        """Then every session's core is the one listening there, the live one too: the key bare or quoted."""
        cfg = os.path.join(os.environ["HOME"], ".config", "herdr-core", "config.toml")
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        self.addCleanup(os.remove, cfg)
        for line in ('socket = "/run/user/1/herdr-core/shepherdr.sock"', '"socket" = "/run/user/1/x.sock"',
                     "'socket'='/run/user/1/x.sock'"):
            with self.subTest(line):
                with open(cfg, "w") as f:
                    f.write(line + "\n")
                self.assertIn("pins one socket for every session", self.why("hc"))

    def test_herdr_app_stays_refused(self):
        self.assertIn("HOME is", self.why("herdr-app"))
        self.assertIsNone(self.why("git"), "only hc, herdr-core and herdr-app are guarded at all")


class RealAddAndStart(unittest.TestCase):
    """#410: the real add and start, as an Assistant runs them, in a throwaway Shepherdr: no helper patched, only
    herdr-core's CLI is the harness's fake, which records the worker it would start."""

    def test_an_assistant_adds_and_starts_a_task(self):
        with harness.Throwaway(name="add") as th:
            repo = th.repo()
            a = th.add_assistant("sp1", cwd=repo)
            r = th.ht("add", "Fix the login", "--space", "sp1", "--prompt", "Make it say fixed.", "--here", cwd=repo, terminal=a)
            self.assertEqual(r["code"], 0, r["err"] + r["out"])
            r = th.ht("start", "1", cwd=repo, terminal=a)
            self.assertEqual(r["code"], 0, r["err"] + r["out"])
            [task] = th.tasks()
            self.assertEqual((task["title"], task["state"]), ("Fix the login", "running"))
            # the worker it started (the fake hc keeps each `hc run`): its task's labels, the Assistant its parent, the
            # brief its first message, its agent this throwaway's stand-in
            [worker] = [s for s in th.sends() if (s.get("labels") or {}).get("shepherdr.task")]
            self.assertTrue(worker["labels"]["shepherdr.task"].endswith("#1"), worker["labels"])
            self.assertEqual((worker["labels"].get("shepherdr.agent"), worker["parent"], worker["name"]),
                             ("claude", a, "shop-1-fix-the-login"))
            self.assertIn('Your task, "Fix the login":\nMake it say fixed.', worker["argv"][-1])
            self.assertIn(th.session, worker["argv"], "guarded for its own throwaway session")
            self.assertTrue(os.path.isdir(th.root))
        self.assertFalse(os.path.exists(th.root), "closed: its folders are gone")
        self.assertFalse(os.path.exists(th.run_dir))


class Folders(unittest.TestCase):
    def test_short_dir_holds_a_core_socket(self):
        long = os.path.join(tempfile.gettempdir(), "x" * 80)
        os.makedirs(long, exist_ok=True)
        self.addCleanup(shutil.rmtree, long, True)
        with mock.patch.object(home_guard, "SHARED_TMP", long), mock.patch.object(tempfile, "tempdir", long):
            d = harness.short_dir("t")
        self.addCleanup(shutil.rmtree, d, True)
        sock = os.path.join(d, "herdr-core", f"{'s' * harness.SESSION_MAX}.holder.12345678.sock")
        self.assertLessEqual(len(os.fsencode(sock)), harness.SOCKET_MAX, sock)
        # right at the limit: a temp folder one byte too long for the room is passed over
        fits = harness.SOCKET_MAX - harness.CORE_ROOM - 1 - 1 - len("t") - 8
        edge = os.path.join("/", "x" * (fits - 1))
        with mock.patch.object(home_guard, "SHARED_TMP", edge + "y"), mock.patch.object(tempfile, "tempdir", edge + "é"), \
                mock.patch.object(tempfile, "mkdtemp", lambda prefix, dir: os.path.join(dir, prefix + "12345678")):
            self.assertEqual(harness.short_dir("t"), "/tmp/t12345678", "both a byte too long (é is two bytes)")
            harness._made.pop()
        self.assertIn(d, harness._made, "removed at the run's end if the test doesn't")

    def test_a_throwaway_is_never_a_live_session(self):
        for s in harness.LIVE_SESSIONS:
            with self.subTest(s), self.assertRaises(AssertionError):
                harness.Throwaway(name="x", session=s)

    def test_its_env_names_only_its_own(self):
        with harness.Throwaway(name="env") as th:
            e = th.env()
            self.assertEqual((e["HC_SESSION"], e["SHEPHERDR_SESSION"]), (th.session, th.session))
            self.assertTrue(e["PATH"].startswith(th.bin + ":"))
            for k in ("SHEPHERDR_TASK_STORE", "SHEPHERDR_TASK_SETTINGS", "SHEPHERDR_DATA", "TMPDIR", "XDG_STATE_HOME"):
                self.assertTrue(e[k].startswith(th.root), k)
            self.assertEqual(e["XDG_RUNTIME_DIR"], th.run_dir)
            self.assertTrue(e["XDG_CONFIG_HOME"].startswith(th.root), "herdr-core's config its own: no pin")
            with open(th.settings) as f:
                self.assertEqual(json.load(f)["everywhere"]["machine"], dict.fromkeys(harness.START_LIMITS))
            self.assertFalse(th.running(), "no real core: nothing listens")

    def test_settings_merge_and_worktrees_stay_inside(self):
        with harness.Throwaway(name="set", settings={"tasks": {"review_rounds": 1, "worktree_root": "/elsewhere"},
                                                    "machine": {"start_load": 9}}) as th:
            with open(th.settings) as f:
                every = json.load(f)["everywhere"]
            self.assertEqual(every["tasks"], {"review_rounds": 1, "worktree_root": th.worktrees()})
            self.assertEqual(every["machine"], {**dict.fromkeys(harness.START_LIMITS), "start_load": 9})
            self.assertTrue(th.worktrees().startswith(th.root))

    def test_a_core_that_wont_stop_fails_close(self):
        th = harness.Throwaway(name="stop", real_core=True)
        self.addCleanup(shutil.rmtree, th.root, True)
        self.addCleanup(shutil.rmtree, th.run_dir, True)
        stop = mock.Mock(returncode=1, stderr="refused", stdout="")
        with mock.patch.object(th, "running", return_value=True), mock.patch.object(th, "hc", return_value=stop), \
                mock.patch.object(harness.throwaway.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "didn't stop .*exit 1, refused"):
                th.close()
        self.assertTrue(os.path.isdir(th.run_dir), "its folders stay for a look")
        self.assertFalse(th.closed, "closed again at the run's end")

    def test_a_stop_that_never_answers_still_ends_its_processes(self):
        th = harness.Throwaway(name="hang", real_core=True)
        self.addCleanup(shutil.rmtree, th.root, True)
        self.addCleanup(shutil.rmtree, th.run_dir, True)
        p = subprocess.Popen(["sleep", "60"], env=th.env())
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        hang = mock.Mock(side_effect=subprocess.TimeoutExpired(["hc", "server", "stop"], 30))
        with mock.patch.object(th, "running", return_value=True), mock.patch.object(th, "hc", hang), \
                mock.patch.object(harness.throwaway.time, "sleep"), mock.patch.object(harness.throwaway, "is_core", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "no answer in 30 s; 1 of its processes ended"):
                th.close()
        self.assertIsNotNone(p.wait(5), "its last resort ended it")

    def test_as_person_drops_an_agents_marks_only_inside(self):
        with mock.patch.dict(os.environ, {"SHEPHERDR_GUARD_SESSION": "shepherdr", "SHEPHERDR_GUARD_LIVE": "x"}):
            with harness.as_person():
                self.assertFalse(any(k in os.environ for k in harness.AGENT_MARKS))
            self.assertEqual(os.environ["SHEPHERDR_GUARD_SESSION"], "shepherdr")

    def test_unguarded(self):
        self.assertEqual(harness.unguarded("/a/.guard/bin:/usr/bin:/s/.guard/bin/:/bin"), "/usr/bin:/bin")


HC = shutil.which("hc", path=harness.unguarded(os.environ.get("PATH", "")))
REAL_CORE = bool(HC) and os.environ.get("SHEPHERDR_REAL_CORE") == "1"

# A test run of its own: a throwaway whose shepherdr-task start leaves its detached `_track` running (it asks hc every
# 5 s), its mark and folders written down for the run outside, then the test fails, or waits to be signalled.
INNER = '''
import home_guard  # noqa: F401
import harness

import json
import os
import time
import unittest


class Inner(unittest.TestCase):
    def test_it(self):
        th = harness.Throwaway(name="inner", real_core=os.environ["INNER_CORE"] == "1")
        if th.real_core:
            r = th.hc("server", "start")
            self.assertEqual(r.returncode, 0, r.stderr)
        repo = th.repo()
        a = th.add_assistant("sp1", cwd=repo)
        for args in (("add", "Fix it", "--space", "sp1", "--prompt", "Fix it.", "--here"), ("start", "1")):
            r = th.ht(*args, cwd=repo, terminal=a)
            self.assertEqual(r["code"], 0, r["err"] + r["out"])
        until = time.time() + 10
        while not any("_track" in argv for argv in th.marked().values()) and time.time() < until:
            time.sleep(0.1)
        with open(os.environ["INNER_OUT"], "w") as f:
            json.dump({"token": th.token, "root": th.root, "run_dir": th.run_dir, "socket": th.socket(),
                       "running": sorted(" ".join(a[:3]) for a in th.marked().values())}, f)
        if os.environ["INNER_END"] == "fail":
            self.fail("on purpose: a test that fails with its throwaway open")
        time.sleep(120)
'''


class EndsWithTheTest(unittest.TestCase):
    """#530: what a throwaway started ends with its test, which fails or is interrupted with it open. Before, shepherdr-task's
    detached `_track` outlived it, and once its fake hc was removed, its next `hc get` reached the real hc, which started
    a real herdr-core for the test's session."""

    def run_inner(self, end, core=False):
        d = tempfile.mkdtemp(prefix="inner-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "test_inner.py"), "w") as f:
            f.write(INNER)
        out = os.path.join(d, "out.json")
        env = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.abspath(__file__)), "INNER_OUT": out,
               "INNER_END": "fail" if end == "fail" else "wait", "INNER_CORE": "1" if core else "0"}
        p = subprocess.Popen([sys.executable, "-m", "unittest", "test_inner"], cwd=d, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        if end != "fail":
            until = time.time() + 60
            while not os.path.exists(out) and p.poll() is None and time.time() < until:
                time.sleep(0.1)
            time.sleep(0.2)
            p.send_signal(end)
        text = p.communicate(timeout=120)[0]
        with open(out) as f:
            seen = json.load(f)
        self.assertNotEqual(p.returncode, 0, text)
        self.assertTrue(any("_track" in r for r in seen["running"]), f"its _track ran while it was open: {seen}\n{text}")
        if core:
            self.assertTrue(any(" serve" in r for r in seen["running"]), seen)
        return seen, text

    def assert_nothing_left(self, seen, text):
        self.assertEqual(harness.throwaway.marked(seen["token"]), {}, text)
        self.assertFalse(harness.socket_up(seen["socket"]), "no core answers for its session")
        self.assertFalse(os.path.exists(seen["root"]), text)
        self.assertFalse(os.path.exists(seen["run_dir"]), text)

    def test_a_failing_test_leaves_nothing_running(self):
        seen, text = self.run_inner("fail")
        self.assertIn("on purpose", text)
        self.assert_nothing_left(seen, text)

    def test_sigterm_leaves_nothing_running(self):
        self.assert_nothing_left(*self.run_inner(signal.SIGTERM))

    def test_ctrl_c_leaves_nothing_running(self):
        self.assert_nothing_left(*self.run_inner(signal.SIGINT))

    @unittest.skipUnless(REAL_CORE, "a real herdr-core: SHEPHERDR_REAL_CORE=1")
    def test_a_failing_test_with_a_real_core_leaves_no_server(self):
        seen, text = self.run_inner("fail", core=True)
        self.assert_nothing_left(seen, text)

    def test_end_takes_only_its_own(self):
        th = harness.Throwaway(name="own")
        self.addCleanup(th.close)
        mine = subprocess.Popen(["sleep", "60"], env=th.env())
        other = subprocess.Popen(["sleep", "60"], env={**th.env(), harness.throwaway.MARK: "another"})
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.assertEqual(set(th.marked()), {mine.pid})
        th.close()
        self.assertIsNotNone(mine.wait(5))
        self.assertIsNone(other.poll(), "another throwaway's process runs on")
        self.assertFalse(os.path.exists(th.root))

    def test_a_throwaway_never_closed_is_closed_at_the_end(self):
        th = harness.Throwaway(name="open")
        self.assertIn(th, harness._open)
        harness._close_open()
        self.assertNotIn(th, harness._open)
        self.assertFalse(os.path.exists(th.root))

    def test_two_throwaways_named_alike_have_their_own_sessions(self):
        with harness.Throwaway(name="same") as a, harness.Throwaway(name="sibling") as b:
            self.assertNotEqual(a.session, b.session)


@unittest.skipUnless(REAL_CORE and shutil.which("bun"), "a real herdr-core and bun: SHEPHERDR_REAL_CORE=1")
class ThrowawayService(unittest.TestCase):
    """#530: one throwaway real service: it answers /api/state, and once closed nothing of it runs or stays."""

    def test_it_answers_then_leaves_nothing(self):
        with harness.Service(jobs=False) as s:
            state = json.loads(s.get("/api/state"))
            self.assertIsInstance(state, dict)
            self.assertTrue(harness.socket_up(s.socket()))
            self.assertTrue(os.path.isdir(s.state), "its core's state folder")
            running = harness.throwaway.marked(s.token)
            self.assertTrue(any(harness.throwaway.is_core(a) for a in running.values()), running)
            self.assertTrue(any("service/main.ts" in a for a in running.values()), running)
        self.assertEqual(harness.throwaway.marked(s.token), {})
        self.assertFalse(harness.socket_up(s.socket()))
        for p in (s.root, s.run_dir, s.state):
            self.assertFalse(os.path.exists(p), p)


class ServiceFolders(unittest.TestCase):
    """A throwaway service reaches nothing of the person's: its core's own runtime folder, Shepherdr's folders (the
    artifacts a page could delete) under its root, this checkout's helpers, and no core a config pins."""

    def test_its_env_keeps_everything_its_own(self):
        s = harness.Service()
        self.addCleanup(s.close)
        e = s.env()
        for k in ("SHEPHERDR_HOME", "SHEPHERDR_DATA", "SHEPHERDR_TASK_STORE", "SHEPHERDR_TASK_SETTINGS", "XDG_RUNTIME_DIR",
                  "HERDR_APP_HOME"):
            self.assertTrue(e[k].startswith(s.root) or e[k].startswith(s.run_dir), (k, e[k]))
        self.assertEqual(e["SHEPHERDR_HERDR_TASK"], os.path.join(s.bin, "shepherdr-task"))
        self.assertEqual(e["SHEPHERDR_HERDR_ARTIFACT"], os.path.join(s.bin, "shepherdr-artifact"))
        self.assertEqual((e["SHEPHERDR_SESSION"], e["HC_SESSION"], e["SHEPHERDR_TASK_THROWAWAY"], e["SHEPHERDR_JOBS"]),
                         (s.session, s.session, "1", "off"))
        self.assertNotIn("CLAUDE_CODE_CHILD_SESSION", e)
        self.assertNotIn(s.session, harness.LIVE_SESSIONS)
        with open(os.path.join(s.bin, "shepherdr-artifact")) as f:
            self.assertIn(os.path.join(harness.ROOT, "mods", "artifacts", "bin", "shepherdr-artifact"), f.read())

    def test_its_agents_shepherdr_task_reaches_its_core(self):
        """Feedback 1014d6bb46: its Assistant's add and its worker's ready run shepherdr-task with the service's env;
        the throwaway switch lets them run hc there (its app home is inside its runtime folder)."""
        s = harness.Service()
        self.addCleanup(s.close)
        self.assertTrue(base.own_app_home(s.env()["HERDR_APP_HOME"], s.run_dir))
        with mock.patch.dict(os.environ, s.env(), clear=True), mock.patch.object(base, "SESSION", s.session):
            self.assertIsNone(base.not_real())

    @unittest.skipUnless(shutil.which("bun"), "needs bun")
    def test_an_older_checkout_is_refused(self):
        """A tree whose service reads SHEPHERDR_HOME only with a LAYOUT file (before #530) would list and delete the
        person's artifacts from its page: refused before anything starts, and nothing left."""
        tree = tempfile.mkdtemp(prefix="shep-old-tree-")
        self.addCleanup(shutil.rmtree, tree, True)
        os.makedirs(os.path.join(tree, "core"))
        with open(os.path.join(tree, "core", "paths.js"), "w") as f:
            f.write("export const isMigrated = (t, r = false) => !r && Number(String(t ?? '').trim()) >= 2;\n")
        os.makedirs(os.path.join(tree, "mods", "artifacts", "bin"))
        shutil.copy(os.path.join(harness.ROOT, "mods", "artifacts", "bin", "shepherdr-artifact"),
                    os.path.join(tree, "mods", "artifacts", "bin", "shepherdr-artifact"))
        s = harness.Service(tree=tree)
        self.addCleanup(s.close)
        with self.assertRaisesRegex(RuntimeError, "isn't safe to run as a throwaway: its service keeps your own folders"):
            with s:
                pass
        self.assertFalse(os.path.exists(s.root) or os.path.exists(s.run_dir), "its folders are removed")
        self.assertFalse(os.path.exists(s.socket()), "no core started")

    def test_its_artifacts_are_its_own(self):
        """Its shepherdr-artifact's store is under its root, never the person's (~/.herdr's old folder or the new one)."""
        s = harness.Service()
        self.addCleanup(s.close)
        r = subprocess.run([os.path.join(s.bin, "shepherdr-artifact"), "where"], env=s.env(), cwd=s.root,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["store"].startswith(os.path.join(s.shep, "data")), r.stdout)

    def test_a_rolled_back_layout_is_refused(self):
        mark = os.path.join(os.environ["HOME"], ".herdr", ".layout-rollback")
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        open(mark, "w").close()
        self.addCleanup(os.remove, mark)
        with self.assertRaisesRegex(RuntimeError, "rolled back"):
            harness.Service()

    def test_a_config_that_pins_one_socket_is_refused(self):
        cfg = os.path.join(os.environ["HOME"], ".config", "herdr-core", "config.toml")
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        self.addCleanup(os.remove, cfg)
        with open(cfg, "w") as f:
            f.write('socket = "/run/user/1/herdr-core/default.sock"\n')
        with mock.patch.dict(os.environ):
            os.environ.pop("XDG_CONFIG_HOME", None)
            with self.assertRaisesRegex(RuntimeError, "pins one socket"):
                harness.Service()

    def test_macos_ps_lines(self):
        tag = f"{harness.throwaway.MARK}=abc"
        text = (f"  101 /usr/bin/python3 /x/shepherdr-task _track 1 t1 --folder /f HOME=/h {tag} PATH=/b\n"
                f"  102 /usr/bin/python3 /x/shepherdr-task _track 1 t1 HOME=/h {tag}def\n"
                f"  103 /Users/x/.local/bin/herdr-core serve {tag} HC_SESSION=th1\n")
        got = harness.throwaway.parse_ps(text, tag)
        self.assertEqual(set(got), {101, 103}, "an exact mark only")
        self.assertIn("_track", got[101])
        self.assertTrue(harness.throwaway.is_core(got[103]))

    def test_a_state_folder_it_didnt_make_stays(self):
        s = harness.Service(jobs=False)
        self.addCleanup(s.close)
        os.makedirs(s.state)
        self.addCleanup(shutil.rmtree, s.state, True)
        s2 = harness.Service(jobs=False, session=s.session)
        s2.close()
        self.assertTrue(os.path.isdir(s.state), "only names it created")


@unittest.skipUnless(REAL_CORE, "a real herdr-core: SHEPHERDR_REAL_CORE=1")
class RealCore(unittest.TestCase):
    """#276: `hc server status` starts a stopped core, so a harness never asks it: close() looks at the socket, stops
    the core only while it runs, and leaves it stopped."""

    def test_a_real_throwaway_core_stops_and_stays_stopped(self):
        th = harness.Throwaway(name="core", real_core=True)
        try:
            r = th.hc("server", "start")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(th.running())
            sock = th.socket()
        finally:
            th.close()
        self.assertFalse(harness.socket_up(sock), "stopped")
        self.assertFalse(os.path.exists(th.run_dir))


if __name__ == "__main__":
    unittest.main()
