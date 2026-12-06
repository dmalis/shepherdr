"""dmalis/shepherdr#848 (docs/specs/channels.md "How Insiders installs"): Insiders' own install under its root, beside
Stable, on scratch homes (--root) only. Its releases and `current`, the next run's recovery, its templates safe from
Stable's rename pass, its uninstall, doctor, the entry's refusals, the person's allow, and the runner's checks.

Every shared file of the scratch home (Stable's install, its commands, the agents' config, Stable's templates) is
read-only while Insiders installs and uninstalls: a write there fails the test."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHEPHERDR = os.path.join(ROOT, "bin", "shepherdr")
TASK_CLI = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
import fake_scheduler  # noqa: E402
from shepherdr_task import channel_install, layout  # noqa: E402

IROOT = ".local/share/shepherdr-insiders"
TPL = ".config/herdr-core/templates"
OLD = "herdr" + "-task"   # an old name of shepherdr-task's, which Stable's rename pass rewrites (test_rename.py's kind)
UNIT = ".config/systemd/user/shepherdr-insiders.service"
# Shared with Stable: never written by Insiders' install or uninstall
SHARED = {".claude/settings.json": '{"hooks": {"Stop": [{"command": "stable-hook"}]}}\n',
          ".codex/config.toml": 'model = "x"\n',
          ".local/bin/shepherdr-task": "#!/bin/sh\necho stable\n",
          ".local/share/shepherdr/installed.json": '{"version": "3.2.31"}\n',
          ".config/herdr-app/keys.json": "{}\n",
          ".config/systemd/user/shepherdr.service": "[Service]\nExecStart=stable\n",
          f"{TPL}/worker.md": f"---\nname: worker\n---\nStable's worker, old name: {OLD}.\n"}


def env_for(home, **more):
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("SHEPHERDR_", "HC_", "HERDR_", "XDG_", "CLAUDECODE"))}
    # the run's own runtime folder (test/home_guard.py), kept: with none, a herdr-core call falls back to the real one
    # (dmalis/shepherdr#899)
    return {**keep, "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"], **more}


def run(home, *args, ok=True, env=None):
    args = list(args)
    if args and args[0] in ("install", "update"):
        args.append("--no-build")
    p = subprocess.run([sys.executable, SHEPHERDR, *args, "--root", home], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, env=env or env_for(home))
    if ok and p.returncode != 0:
        raise AssertionError(f"shepherdr {' '.join(args)} failed ({p.returncode}):\n{p.stdout}\n{p.stderr}")
    return p


def fake_proc(d, procs, ns="pid:[4026531836]"):
    """A fake /proc: each (pid, name, environment or None: unreadable), each the parent of the one before, up to the
    last (as pid 1, whose parent is 0); the first is the caller (self-pid). ns: each one's pid namespace (default the
    kernel's first)."""
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "self-pid"), "w") as f:
        f.write(str(procs[0][0]))
    for i, (pid, name, env) in enumerate(procs):
        parent = procs[i + 1][0] if i + 1 < len(procs) else 0
        p = os.path.join(d, str(pid))
        os.makedirs(os.path.join(p, "ns"), exist_ok=True)
        os.symlink(ns, os.path.join(p, "ns", "pid"))
        with open(os.path.join(p, "stat"), "w") as f:
            f.write(f"{pid} ({name}) S {parent} 0 0\n")
        with open(os.path.join(p, "comm"), "w") as f:
            f.write(name + "\n")
        if env is not None:
            with open(os.path.join(p, "environ"), "wb") as f:
                f.write(b"".join(f"{k}={v}".encode() + b"\0" for k, v in env.items()))


def read(p):
    with open(p) as f:
        return f.read()


def snapshot(home):
    out = {}
    for rel in SHARED:
        with open(os.path.join(home, rel)) as f:
            out[rel] = f.read()
    return out


class TheInstallerRunsInTheTestsOwnRuntimeFolder(unittest.TestCase):
    def test_the_installers_environment_names_the_runs_own_runtime_folder(self):
        """dmalis/shepherdr#899: without XDG_RUNTIME_DIR the installer's herdr-core calls fall back to the real runtime
        folder (/run/user/<uid>), where a core under `shepherdr-insiders` held the live Insiders session's name. The
        person's other XDG folders stay out; the runtime folder is the run's own (test/home_guard.py)."""
        e = env_for("/home-of-no-one")
        self.assertEqual(e["XDG_RUNTIME_DIR"], os.environ["XDG_RUNTIME_DIR"])
        self.assertFalse(home_guard.in_real_runtime(e["XDG_RUNTIME_DIR"]))
        self.assertEqual({k for k in e if k.startswith("XDG_")}, {"XDG_RUNTIME_DIR"})


class Home(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="shep-ins-")
        self.addCleanup(self.cleanup)
        for rel, text in SHARED.items():
            p = os.path.join(self.home, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        self.root = os.path.join(self.home, IROOT)
        self.locked = []

    def cleanup(self):
        self.unlock()
        shutil.rmtree(self.home, True)

    def lock(self):
        """Stable's shared files and folders read-only (the templates and systemd folders stay writable: Insiders'
        own files go there beside Stable's, whose files are read-only)."""
        for rel in SHARED:
            p = os.path.join(self.home, rel)
            os.chmod(p, 0o444)
            self.locked.append(p)
            d = os.path.dirname(p)
            if not d.endswith(("templates", os.path.join("systemd", "user"))) and d not in self.locked:
                os.chmod(d, 0o555)
                self.locked.append(d)

    def unlock(self):
        for p in reversed(self.locked):
            os.chmod(p, (stat.S_IMODE(os.stat(p).st_mode) | 0o200))
        self.locked = []

    def p(self, *rel):
        return os.path.join(self.home, *rel)

    def r(self, *rel):
        return os.path.join(self.root, *rel)

    def install(self, *more, ok=True):
        return run(self.home, "install", "--channel", "insiders", *more, ok=ok)

    def current(self):
        return os.path.basename(os.readlink(self.r("current")))


class InstallUnderItsRoot(Home):
    def test_install_puts_everything_under_its_root_and_touches_nothing_shared(self):
        before = snapshot(self.home)
        self.lock()
        out = self.install().stdout
        self.assertIn("Shepherdr Insiders install", out)
        rid = self.current()
        self.assertEqual(os.readlink(self.r("current")), os.path.join("releases", rid))
        for f in (".complete", ".healthy", "service/main.ts", "mods/tasks/bin/shepherdr-task", "bin/shepherdr"):
            self.assertTrue(os.path.exists(self.r("releases", rid, f)), f)
        self.assertEqual(layout.marker(self.root), "insiders")
        # its commands through current, bound to its root, never ~/.local/bin
        for name in channel_install.COMMANDS:
            text = read(self.r("bin", name))
            self.assertIn(os.path.join(self.r("current"), channel_install.COMMANDS[name]), text)
            self.assertIn(f"SHEPHERDR_ROOT='{self.root}'", text)
            self.assertTrue(os.access(self.r("bin", name), os.X_OK), name)
        self.assertEqual(sorted(os.listdir(self.p(".local/bin"))), ["shepherdr-task"])
        # its unit: its own name, root, session and port
        with open(self.p(UNIT)) as f:
            unit = f.read()
        for line in (f"Environment=SHEPHERDR_ROOT={self.root}\n", "Environment=SHEPHERDR_SESSION=shepherdr-insiders\n",
                     "Environment=SHEPHERDR_PORT=7789\n", f"ExecStart=", f"{self.root}/current/service/main.ts\n"):
            self.assertIn(line, unit)
        # its templates by its prefix, beside Stable's
        names = sorted(os.listdir(self.p(TPL)))
        self.assertEqual(names, ["insiders-assistant.md", "insiders-reviewer.md", "insiders-worker.md", "worker.md"])
        self.unlock()
        self.assertEqual(snapshot(self.home), before)
        # its folders on today's layout from the start, nothing old
        self.assertTrue(os.path.isdir(self.r("data")))
        self.assertFalse(os.path.exists(self.p(".herdr")))

    def test_a_release_the_record_lists_failed_is_never_started_again(self):
        """#846's must-keep 2: a release recorded as failed never starts, not through a direct install of the same id
        (it is refused before anything is written: no mark comes back, current stays) and not from `current` at the
        next boot of the user manager (the unit's condition: a `.failed` mark on current's release, written by the
        record's own save, which the unit asks and a systemd without our code can't skip)."""
        self.install()
        rid = self.current()
        r = channel_install.Root(self.root, self.home)
        r.save(dict(r.record(), failed=[rid], passed=[]))
        os.remove(self.r("releases", rid, ".healthy"))
        open(self.r("releases", rid, ".failed"), "w").close()       # what the pipeline's note leaves (test_install)
        guard = self.p(UNIT + ".d", "failed-release.conf")
        with open(self.p(UNIT)) as f:       # an older installer's rollback writes its own unit: the guard is a drop-in
            plain = f.read().replace("ConditionPathExists", "x")
        with open(self.p(UNIT), "w") as f:
            f.write(plain)
        with open(guard) as f:
            self.assertEqual(f.read(), f"[Unit]\nConditionPathExists=!{self.root}/current/.failed\n")
        out = self.install(ok=False)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("failed on this channel", out.stdout + out.stderr)
        self.assertFalse(os.path.exists(self.r("releases", rid, ".healthy")), "never marked healthy again")
        self.assertEqual(self.current(), rid)

    def test_the_services_answer_is_waited_for_by_the_clock_never_by_a_count_of_tries(self):
        """Layer 4a: `answers(wait=30)` is thirty seconds on the monotonic clock, each request cut to the time left,
        however long each try takes: a service that never answers (every request runs its whole timeout) is given up
        on at the deadline, not after sixty tries of two and a half seconds."""
        self.install()
        r = channel_install.Root(self.root, self.home)
        t, asked = [0.0], []

        def urlopen(url, timeout=None):
            asked.append(timeout)
            t[0] += timeout
            raise OSError("timed out")
        with mock.patch.object(channel_install.time, "monotonic", lambda: t[0]), \
                mock.patch.object(channel_install.time, "sleep", lambda d: t.__setitem__(0, t[0] + d)), \
                mock.patch.object(channel_install.urllib.request, "urlopen", urlopen):
            ok, why = channel_install.answers(r, wait=30)
        self.assertFalse(ok)
        self.assertIn("no answer on port", why)
        self.assertGreaterEqual(t[0], 30)
        self.assertLess(t[0], 31, "never past the deadline")
        self.assertLessEqual(max(asked), 2)

    def test_no_request_starts_past_the_deadline(self):
        """Review round 2: a try that ends near the deadline is not followed by another past it (the nap is cut to the
        time left, and the deadline is looked at again after it)."""
        self.install()
        r = channel_install.Root(self.root, self.home)
        t, asked = [0.0], []

        def urlopen(url, timeout=None):
            asked.append(t[0])
            t[0] += 1.8
            raise OSError("refused")
        with mock.patch.object(channel_install.time, "monotonic", lambda: t[0]), \
                mock.patch.object(channel_install.time, "sleep", lambda d: t.__setitem__(0, t[0] + d)), \
                mock.patch.object(channel_install.urllib.request, "urlopen", urlopen):
            ok, why = channel_install.answers(r, wait=2)
        self.assertEqual((ok, asked), (False, [0.0]))
        self.assertLessEqual(t[0], 2.0001)

    def test_uninstall_keeps_the_persons_own_overrides_of_the_unit(self):
        """Review round 2: only the guard's own drop-in goes with the unit, never the person's override.conf beside it."""
        self.install()
        mine = self.p(UNIT + ".d", "override.conf")
        with open(mine, "w") as f:
            f.write("[Service]\nEnvironment=X=1\n")
        run(self.home, "uninstall", "--channel", "insiders")
        self.assertFalse(os.path.exists(self.p(UNIT + ".d", "failed-release.conf")))
        self.assertTrue(os.path.isfile(mine), "the person's override stays")

    def test_its_commands_run_as_insiders_with_no_variable(self):
        self.install()
        env = env_for(self.home)
        r = subprocess.run([self.r("bin", "shepherdr"), "version"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(insiders)", r.stdout)
        # and Stable's variable for another root is refused before anything runs
        r = subprocess.run([self.r("bin", "shepherdr"), "version"], capture_output=True, text=True,
                           env=dict(env, SHEPHERDR_ROOT=self.p("elsewhere")))
        self.assertEqual(r.returncode, 2)
        self.assertIn("refused", r.stderr)

    def test_install_again_keeps_three_releases_and_current_last(self):
        self.install()
        seen = [self.current()]
        src = tempfile.mkdtemp(prefix="shep-src-")
        self.addCleanup(shutil.rmtree, src, True)
        tree = os.path.join(src, "s")
        shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".private"))
        for n in range(3):
            with open(os.path.join(tree, "service", "main.ts"), "a") as f:
                f.write(f"\n// change {n}\n")
            self.install("--source", tree)
            seen.append(self.current())
        self.assertEqual(len(set(seen)), 4)
        self.assertEqual(sorted(os.listdir(self.r("releases"))), sorted(seen[-3:]))
        self.assertEqual(self.current(), seen[-1])

    def test_uninstall_removes_only_insiders(self):
        self.install()
        os.makedirs(self.r("data", "tasks"), exist_ok=True)
        before = snapshot(self.home)
        self.lock()
        run(self.home, "uninstall", "--channel", "insiders")
        self.unlock()
        for gone in ("current", "releases", "bin", "installed.json"):
            self.assertFalse(os.path.lexists(self.r(gone)), gone)
        self.assertFalse(os.path.exists(self.p(UNIT)))
        self.assertEqual(sorted(os.listdir(self.p(TPL))), ["worker.md"])
        self.assertTrue(os.path.isdir(self.r("data", "tasks")), "its data stays")
        self.assertEqual(snapshot(self.home), before)

    def test_its_commands_keep_its_root_from_a_plain_shell(self):
        """<root>/bin/<command> from a shell with no SHEPHERDR_ROOT works on Insiders' own places, the one-file
        helpers too (they read only the variable): no Insiders command falls back to Stable's stores."""
        self.install()
        r = subprocess.run([self.r("bin", "shepherdr"), "where", "--json"], capture_output=True, text=True,
                           env=env_for(self.home), stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(self.root, r.stdout)
        self.assertNotIn(os.path.join(".local", "share", "shepherdr", ""), r.stdout)
        for name in channel_install.COMMANDS:
            r = subprocess.run([self.r("bin", name), "--help"], capture_output=True, text=True,
                               env=env_for(self.home, SHEPHERDR_ROOT=self.p("elsewhere")), stdin=subprocess.DEVNULL,
                               timeout=60)
            self.assertEqual((r.returncode, "refused" in r.stderr), (2, True), name)

    def test_a_release_whose_root_lost_its_marker_refuses(self):
        """Code under <root>/releases/ never runs as Stable when the marker is gone: it refuses instead."""
        self.install()
        os.remove(self.r("channel.json"))
        r = subprocess.run([sys.executable, self.r("current", "bin", "shepherdr"), "uninstall", "--dry-run"],
                           capture_output=True, text=True, env=env_for(self.home), stdin=subprocess.DEVNULL, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("channel.json", r.stderr)

    def test_the_desktop_helper_keeps_a_channels_root(self):
        """shepherdr-desktop finds its agent-desktop in the root's data folder, as every other helper does."""
        self.install()
        d = self.r("data", "agent-desktop", "1.3.1")
        os.makedirs(d)
        with open(os.path.join(d, "agent-desktop"), "w") as f:
            f.write("#!/bin/sh\necho agent-desktop 1.3.1\n")
        os.chmod(os.path.join(d, "agent-desktop"), 0o755)
        r = subprocess.run([self.r("bin", "shepherdr-desktop"), "--status"], capture_output=True, text=True,
                           env=env_for(self.home, HOME=self.home), stdin=subprocess.DEVNULL, timeout=60)
        self.assertIn(self.r("data", "agent-desktop"), r.stdout + r.stderr)

    def test_the_desktop_helpers_state_stays_in_the_root_even_with_stables_rollback_flag(self):
        """Stable's layout rollback flag keeps Stable on ~/.herdr; it never sends a channel's desktop files there."""
        self.install()
        os.makedirs(os.path.join(self.home, ".herdr"), exist_ok=True)
        open(os.path.join(self.home, ".herdr", ".layout-rollback"), "w").close()
        r = subprocess.run([self.r("bin", "shepherdr-desktop"), "--task", "notes#1", "--own", "--state"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60,
                           env=env_for(self.home, HOME=self.home, SHEPHERDR_DESKTOP_DRIVER="own"))
        self.assertTrue(os.path.isdir(self.r("state", "browser")), r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".herdr", "browser")))

    def test_uninstall_keeps_an_edited_template(self):
        """A role template the person edited in Settings stays, as Stable's uninstall keeps edits; the others go."""
        self.install()
        edited = self.p(TPL, "insiders-assistant.md")
        with open(edited, "a") as f:
            f.write("\nMy own line.\n")
        r = run(self.home, "uninstall", "--channel", "insiders")
        self.assertTrue(os.path.exists(edited))
        self.assertIn("My own line.", read(edited))
        self.assertFalse(os.path.exists(self.p(TPL, "insiders-worker.md")))
        self.assertIn("insiders-assistant.md", r.stdout)

    def test_doctor(self):
        self.install()
        r = run(self.home, "doctor", "--channel", "insiders")
        self.assertIn("whole", r.stdout)
        os.remove(self.r("bin", "shepherdr-task"))
        r = run(self.home, "doctor", "--channel", "insiders", ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("shepherdr-task isn't linked", r.stdout)

    def test_stable_commands_are_refused_under_the_root(self):
        self.install()
        for args in (["web", "status"], ["migrate", "--dry-run"]):
            p = subprocess.run([self.r("bin", "shepherdr"), *args], capture_output=True, text=True, env=env_for(self.home))
            self.assertNotEqual(p.returncode, 0, args)


class Entry(Home):
    def test_an_unknown_channel_is_refused(self):
        r = run(self.home, "install", "--channel", "nightly", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(self.root))

    def test_stables_live_session_is_refused(self):
        r = run(self.home, "install", "--channel", "insiders", ok=False, env=env_for(self.home, SHEPHERDR_SESSION="shepherdr"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("Stable's live session", r.stderr)

    def test_an_agents_terminal_cant_install_the_live_root(self):
        p = subprocess.run([sys.executable, SHEPHERDR, "install", "--channel", "insiders", "--no-build"], capture_output=True,
                           text=True, env=env_for(self.home, SHEPHERDR_GUARD_SESSION="x"), stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 77)

    def test_a_dry_run_writes_nothing(self):
        run(self.home, "install", "--channel", "insiders", "--dry-run")
        self.assertFalse(os.path.exists(self.root))

    def test_rollback_to_a_commit_older_than_its_data_is_refused(self):
        self.install()
        w = layout.Where(home=self.home, env={layout.ROOT_VAR: self.root})
        with open(w.layout_file, "w") as f:
            f.write(str(layout.LAYOUT + 1))
        self.assertEqual(w.layout(), layout.LAYOUT + 1)
        r = self.install(ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("newer than", r.stderr)


class Recovery(Home):
    """The next run's start (channel_install.recover), on a scratch home: health is the files' only."""

    def setUp(self):
        super().setUp()
        layout.write_marker(self.root, "insiders")
        self.R = channel_install.Root(self.root, self.home)
        os.makedirs(self.R.bin)
        for name in channel_install.COMMANDS:
            os.symlink(os.path.join(self.R.current, channel_install.COMMANDS[name]), os.path.join(self.R.bin, name))

    def release(self, rid, complete=True, healthy=True, age=0, knows=layout.LAYOUT, passed=None):
        """A release on disk; a healthy one also passed the pipeline's doctor (the record's `passed`) unless passed
        says otherwise."""
        if healthy if passed is None else passed:
            rec = self.R.record()
            self.R.save(dict(rec, passed=(rec.get("passed") or []) + [rid]))
        d = self.R.release(rid)
        os.makedirs(d)
        for name in channel_install.COMMANDS.values():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            open(os.path.join(d, name), "w").close()
        os.makedirs(os.path.join(d, "mods", "tasks", "bin", "shepherdr_task"), exist_ok=True)
        with open(os.path.join(d, "mods", "tasks", "bin", "shepherdr_task", "layout.py"), "w") as f:
            f.write(f'ROOT_VAR = "SHEPHERDR_ROOT"\nLAYOUT = {knows}\n')
        if complete:
            open(os.path.join(d, ".complete"), "w").close()
        if healthy:
            open(os.path.join(d, ".healthy"), "w").close()
        os.utime(d, (1000 + age, 1000 + age))

    def test_an_incomplete_release_is_removed(self):
        self.release("a", age=1)
        channel_install.point(self.R, "a")
        self.release("half", complete=False, healthy=False, age=2)
        notes = channel_install.recover(self.R)
        self.assertFalse(os.path.exists(self.R.release("half")))
        self.assertEqual(self.R.current_id(), "a")
        self.assertIn("removed the incomplete release half", notes)

    def test_a_switched_release_never_activated_is_finished(self):
        self.release("a", age=1)
        self.release("b", healthy=False, age=2)
        channel_install.point(self.R, "b")
        channel_install.recover(self.R)
        self.assertEqual(self.R.current_id(), "b")
        self.assertTrue(self.R.healthy("b"))

    def failed(self, *rids):
        """What the pipeline writes when a release fails (tools/sync/channel.unmark): its mark gone, its id in the
        record's `failed`."""
        self.R.save(dict(self.R.record(), failed=list(rids)))

    def test_a_release_the_pipeline_found_failed_is_never_run_again(self):
        """dmalis/shepherdr#848, Codex's check: c passed its activation, the pipeline's doctor failed on it and took
        its mark away. The next run's start never finishes c (that would start it and mark it healthy again): current
        goes back to the last healthy release, as for an incomplete one."""
        self.release("a", age=1)
        self.release("c", healthy=False, age=2)
        channel_install.point(self.R, "c")
        self.failed("c")
        with mock.patch.object(channel_install, "health", side_effect=AssertionError("c was started again")), \
                mock.patch.object(channel_install, "service") as svc:
            notes = channel_install.recover(self.R)
        self.assertEqual(self.R.current_id(), "a")
        self.assertFalse(self.R.healthy("c"))
        self.assertIn(mock.call(self.R, "restart"), svc.call_args_list, "started again on the healthy one")
        self.assertTrue(any("failed" in n and "back on a" in n for n in notes), notes)

    def test_a_failed_release_with_no_way_back_is_left_as_it_is(self):
        self.release("c", healthy=False, age=2)
        channel_install.point(self.R, "c")
        self.failed("c")
        with mock.patch.object(channel_install, "health", side_effect=AssertionError("c was started again")), \
                mock.patch.object(channel_install, "service", side_effect=AssertionError("restarted")):
            channel_install.recover(self.R)
        self.assertEqual(self.R.current_id(), "c")
        self.assertFalse(self.R.healthy("c"))

    def test_a_failed_activation_falls_back_only_to_a_release_still_marked_healthy(self):
        """The installer's own way back (way_back) takes the newest release still marked healthy: one the pipeline
        unmarked (it failed doctor, or is quarantined) is skipped, newer or not."""
        self.release("a", age=1)
        self.release("c", healthy=False, age=2)
        self.release("d", healthy=False, age=3)
        self.failed("c")
        channel_install.point(self.R, "d")
        with mock.patch.object(channel_install, "health", return_value=(False, "no answer")), \
                mock.patch.object(channel_install, "service"):
            ok, why = channel_install.activate(self.R, "d")
        self.assertFalse(ok)
        self.assertEqual(self.R.current_id(), "a", why)

    def test_a_failed_activation_never_falls_back_to_a_release_only_activated(self):
        """Codex's review of #848, the Assistant's call: the way back takes only a release the pipeline's doctor passed
        (the record's `passed`). b passed its activation (marked healthy) but never doctor, newer or not: skipped for a;
        with no release that passed, current stays and says why."""
        self.release("a", age=1)
        self.release("b", age=2, passed=False)
        self.release("d", healthy=False, age=3)
        channel_install.point(self.R, "d")
        with mock.patch.object(channel_install, "health", return_value=(False, "no answer")), \
                mock.patch.object(channel_install, "service"):
            ok, why = channel_install.activate(self.R, "d")
            self.assertEqual((ok, self.R.current_id()), (False, "a"), why)
            self.R.save(dict(self.R.record(), passed=[]))
            channel_install.point(self.R, "d")
            ok, why = channel_install.activate(self.R, "d")
        self.assertEqual((ok, self.R.current_id()), (False, "d"), why)

    def test_after_a_failed_install_the_runner_starts_only_a_release_that_passed_doctor(self):
        """Codex's review of #848: after an install that failed or died, the runner started its service and scheduler
        on whatever current named, the failed release too. Now (channel_run.start_safe) it starts only a release that
        passed doctor: current, or the installer's way back, pointed at first; with neither, nothing starts, and its
        words say so. A passed install starts what it installed. Codex's second review: the failed release's own
        activation may have started it, so both are stopped first and seen stopped, also before a way back starts
        (a plain start would leave the failed one serving); one still running is said, and nothing else starts."""
        from shepherdr_task import channel_run
        self.release("a", age=1)
        self.release("d", healthy=False, age=2)
        did, still = [], [None]
        stop = lambda r, timeout=None, confirm=False: did.append(("stop", self.R.current_id(), confirm)) or still[0]
        with mock.patch.object(channel_run, "start_both", lambda r, **kw: did.append(("start", self.R.current_id()))
                               or ["ok"]), mock.patch.object(channel_run, "stop_both", stop):
            channel_install.point(self.R, "d")
            self.assertEqual(channel_run.start_safe(self.root, ok=True), ["ok"])
            self.assertEqual(did, [("start", "d")], "a passed install: started as it is")
            channel_install.point(self.R, "d")
            self.assertEqual(channel_run.start_safe(self.root), ["ok"])
            self.assertEqual(did[1:], [("stop", "d", True), ("stop", "d", True), ("start", "a")],
                             "a failed install: stopped and seen stopped, then again by `point` before current moves, back on a")
            still[0] = "its service still runs"
            channel_install.point(self.R, "d")
            said = channel_run.start_safe(self.root)
            self.assertEqual(did[4:], [("stop", "d", True)])
            self.assertEqual((said, self.R.current_id()), (["d wasn't started again, but its service still runs"], "d"))
            still[0] = None
            self.R.save(dict(self.R.record(), passed=[]))
            said = channel_run.start_safe(self.root)
        self.assertEqual(did[4:], [("stop", "d", True)] * 2, "nothing started")
        self.assertEqual(self.R.current_id(), "d")
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("nothing started: d didn't pass"), said)

    def test_a_status_stops_a_release_the_record_lists_failed(self):
        """Codex's second review: a first install whose runner passed and started it, then whose doctor failed in the
        pipeline (which lists it failed), kept running. The runner's --status settles it as after a failed install:
        stopped, and its outcome says nothing started; a release not listed failed is left alone. Codex's third review:
        only --status settles it; what --check and an update read first (settle_dead) stays as it was."""
        from shepherdr_task import channel_run
        self.release("d", healthy=False, age=2)
        channel_install.point(self.R, "d")
        channel_run._write(channel_run.outcome_path(self.root), {"state": "ok", "started": ["its service started"]})
        args = types.SimpleNamespace(channel="insiders", source=ROOT, status=True, json=True, id="7", folder=None,
                                     check=False, no_wait=False)
        did = []

        def status():
            with contextlib.redirect_stdout(io.StringIO()):
                channel_run.cmd_update(args)
            return json.loads(read(channel_run.outcome_path(self.root)))
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root}), \
                mock.patch.object(channel_run, "stop_both", lambda r, **kw: did.append("stop")), \
                mock.patch.object(channel_run, "start_both", side_effect=AssertionError("started d")):
            self.assertEqual(status()["started"], ["its service started"])
            self.assertEqual(did, [], "not listed failed: left alone")
            self.R.save(dict(self.R.record(), failed=["d"]))
            self.assertEqual(channel_run.settle_dead(self.root)["started"], ["its service started"])
            self.assertEqual(did, [], "--check's and an update's first read: never a stop")
            u = status()
        self.assertEqual(did, ["stop"])
        self.assertTrue(u["started"][0].startswith("nothing started: d didn't pass"), u)

    def test_both_are_seen_stopped_only_on_a_positive_answer(self):
        """Codex's third review: with the service manager and the core unreachable, the stop check took the errors for
        "stopped" and the runner moved current and started. Now only systemd's not-running exit saying inactive or
        failed, and hc's list (live terminals only) with no scheduler in it, count as stopped (the Assistant's check of
        0786f21: an unknown state, a row with no state, an error are not); anything else is said, and start_safe moves
        and starts nothing."""
        from shepherdr_task import channel_core, channel_run
        fake = os.path.join(self.home, "fakebin")
        os.makedirs(fake)

        def stop(active, ls, load="loaded"):
            for name, body in (("systemctl", f'case "$*" in *is-active*) {active};; *LoadState*) echo {load};; esac'),
                               ("hc", f'[ "$1" = ls ] && {ls}')):
                with open(os.path.join(fake, name), "w") as f:
                    f.write(f"#!/bin/sh\n{body}\nexit 0\n")
                os.chmod(os.path.join(fake, name), 0o755)
            with mock.patch.dict(os.environ, {"PATH": fake + os.pathsep + os.environ["PATH"]}), \
                    mock.patch.object(channel_core, "recorded", lambda r: True), \
                    mock.patch.object(channel_core, "problem", lambda *a, **k: None):
                return channel_run.stop_both(self.root, timeout=10, confirm=True)
        unreachable = "echo 'Failed to connect to bus' >&2; exit 1"
        listed = lambda row: f"""echo '{{"terminals": [{row}]}}'"""
        sched = lambda state: '{"name": "shepherdr-automations"' + (f', "state": "{state}"' if state else "") + "}"
        down, none = "echo inactive; exit 3", listed('{"name": "another", "state": "live"}')
        self.assertIsNone(stop(down, none), "inactive, and no scheduler listed: stopped")
        self.assertIsNone(stop("echo failed; exit 3", listed("")))
        # hc 0.1.23 leaves "name" out for an unnamed terminal (an Assistant): a row with its address and no name is
        # that terminal, never the scheduler (incident 2026-12-04: a running Insiders Assistant held every install)
        unnamed = '{"address": "t2v", "agent": "claude-code", "state": "live", "status": "blocked", "turn": 1}'
        self.assertIsNone(stop(down, listed(unnamed)), "an unnamed Assistant, no scheduler: stopped")
        self.assertIsNone(stop(down, listed(unnamed + ", " + '{"address": "t2w", "name": "another", "state": "live"}')))
        self.assertEqual(stop(down, listed(unnamed + ', {"address": "t2t", "name": "shepherdr-automations", "state": "live"}')),
                         "its scheduler still runs")
        # a fresh root has no unit yet (the first install): systemd's own answer that it isn't loaded is a positive one
        self.assertIsNone(stop("echo unknown; exit 4", none, load="not-found"), "no such unit: nothing runs")
        self.assertEqual(stop("echo unknown; exit 4", none), "its service can't be seen stopped")
        self.assertEqual(stop("echo unknown; exit 4", none, load=""), "its service can't be seen stopped")
        for active, ls, said in (("echo unknown; exit 3", none, "its service can't be seen stopped"),
                                 ("exit 3", none, "its service can't be seen stopped"),
                                 ("echo inactive; exit 4", none, "its service can't be seen stopped"),
                                 (down, listed(sched(None)), "its scheduler can't be seen stopped"),
                                 (down, listed(sched("exited")), "its scheduler can't be seen stopped"),
                                 (down, listed('"x"'), "its scheduler can't be seen stopped"),
                                 (down, "echo '{\"terminals\": 3}'", "its scheduler can't be seen stopped"),
                                 # #846's must-keep 1: a list that isn't a list of terminal rows (named, or unnamed by a string address alone)
                                 # says nothing about a scheduler: one malformed row makes the whole list inconclusive
                                 (down, "echo '{\"terminals\": {}}'", "its scheduler can't be seen stopped"),
                                 (down, "echo '{\"terminals\": \"\"}'", "its scheduler can't be seen stopped"),
                                 (down, "echo '{\"terminals\": null}'", "its scheduler can't be seen stopped"),
                                 (down, "echo '{}'", "its scheduler can't be seen stopped"),
                                 (down, listed("{}"), "its scheduler can't be seen stopped"),
                                 (down, listed('{"name": 3}'), "its scheduler can't be seen stopped"),
                                 # no name and no address, a name that isn't a string: still not a row that says anything
                                 (down, listed('{"state": "live"}'), "its scheduler can't be seen stopped"),
                                 (down, listed('{"address": "t2v", "name": null}'), "its scheduler can't be seen stopped"),
                                 (down, listed('{"address": 7}'), "its scheduler can't be seen stopped"),
                                 (unreachable, unreachable,
                                  "its service can't be seen stopped; its scheduler can't be seen stopped"),
                                 ("echo active", listed(sched("live")), "its service still runs; its scheduler still runs")):
            with self.subTest(active=active, ls=ls):
                self.assertEqual(stop(active, ls), said)
        self.release("a", age=1)
        self.release("d", healthy=False, age=2)
        channel_install.point(self.R, "d")
        with mock.patch.object(channel_run, "stop_both", lambda r, **kw: "its service can't be seen stopped"), \
                mock.patch.object(channel_run, "start_both", side_effect=AssertionError("started")):
            said = channel_run.start_safe(self.root)
        self.assertEqual((said, self.R.current_id()), (["d wasn't started again, but its service can't be seen stopped"], "d"))

    def test_a_recorded_core_always_has_its_scheduler_seen_stopped(self):
        """Layer 4b, 4a's follow-up: whatever systemd says of the service (a unit it doesn't know, a first install
        with no `current` included), a channel with a recorded core counts as stopped only when its core's own list
        shows no scheduler. No launchd form: a channel's install is refused on macOS."""
        from shepherdr_task import channel_core, channel_run
        fake = os.path.join(self.home, "fakebin")
        os.makedirs(fake)
        self.assertFalse(os.path.lexists(os.path.join(self.root, "current")))
        unknown = 'case "$*" in *is-active*) echo unknown; exit 4;; *LoadState*) echo not-found;; esac'
        for ls, said in (('echo \'{"terminals": [{"name": "shepherdr-automations", "state": "live"}]}\'', "its scheduler still runs"),
                         ("exit 1", "its scheduler can't be seen stopped"),
                         ('echo \'{"terminals": []}\'', None)):
            for name, body in (("systemctl", unknown), ("hc", f'[ "$1" = ls ] && {{ {ls}; }}')):
                with open(os.path.join(fake, name), "w") as f:
                    f.write(f"#!/bin/sh\n{body}\nexit 0\n")
                os.chmod(os.path.join(fake, name), 0o755)
            with self.subTest(ls=ls), mock.patch.dict(os.environ, {"PATH": fake + os.pathsep + os.environ["PATH"]}), \
                    mock.patch.object(channel_core, "recorded", lambda r: True), \
                    mock.patch.object(channel_core, "problem", lambda *a, **k: None):
                self.assertEqual(channel_run.stop_both(self.root, timeout=10, confirm=True), said)

    def test_a_way_back_whose_second_stop_isnt_seen_is_said_never_raised(self):
        """`point` stops both again before it moves current. When that stop isn't seen, the runner's start says so in
        words and starts nothing: its caller (the child's `finally`) still writes the outcome."""
        from shepherdr_task import channel_run
        self.release("a", age=1)
        self.release("d", healthy=False, age=2)
        channel_install.point(self.R, "d")
        stops = [None, "its service still runs"]     # the runner's own Root is on its real home
        with mock.patch.object(channel_run, "stop_both", lambda r, **kw: stops.pop(0)), \
                mock.patch.object(channel_run, "start_both", side_effect=AssertionError("started")):
            said = channel_run.start_safe(self.root)
        self.assertEqual((self.R.current_id(), stops), ("d", []))
        self.assertEqual(len(said), 1)
        self.assertIn("d wasn't started again", said[0])
        self.assertIn("its service still runs", said[0])

    def test_an_existing_channel_with_no_unit_file_is_still_seen_stopped_before_an_install(self):
        """Review round 3, blocker 2: through the runner, with the real stop check, `systemctl stop` and `hc kill`
        failing and no unit file: on a channel that has a `current`, systemd's "no such unit" says nothing about what
        runs, so the installer is never called. Only with no `current` is it a first install, which goes on."""
        from shepherdr_task import channel_core, channel_run
        fake = os.path.join(self.home, "fakebin")
        os.makedirs(fake)
        asked = os.path.join(self.home, "asked")
        listed = lambda rows: f"""echo '{{"terminals": [{rows}]}}'"""
        scheduler = '{"name": "shepherdr-automations", "state": "live"}'

        def run(active, ls, booted=True):
            for name, body in (("systemctl", f'case "$*" in *" stop "*) exit 1;; *is-active*) {active};; '
                                             '*LoadState*) echo not-found;; esac'),
                               ("hc", f'case "$1" in kill) exit 1;; ls) {ls};; esac')):
                with open(os.path.join(fake, name), "w") as f:
                    f.write(f'#!/bin/sh\necho "{name} $*" >> {asked}\n{body}\nexit 0\n')
                os.chmod(os.path.join(fake, name), 0o755)
            channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})
            env = {layout.ROOT_VAR: self.root, "HOME": self.home, "PATH": fake + os.pathsep + os.environ["PATH"]}
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(channel_core, "recorded", lambda r: booted), \
                    mock.patch.object(channel_core, "problem", lambda *a, **k: None), \
                    mock.patch.object(channel_core, "env_problem", lambda *a, **k: None), \
                    mock.patch.object(channel_run, "boot", lambda r: None), \
                    mock.patch.object(channel_run, "start_safe", lambda r, **kw: []), \
                    mock.patch.object(channel_run, "install", return_value=(0, "done")) as ran:
                channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))
            return ran.called, json.loads(read(channel_run.outcome_path(self.root)))["tail"]

        self.release("a", age=1)
        channel_install.point(self.R, "a")
        self.assertFalse(os.path.exists(self.R.unit))
        unknown = "echo unknown; exit 4"
        for active, ls, said in ((unknown, listed(""), "its service can't be seen stopped"),
                                 ("echo active", listed(scheduler), "its service still runs; its scheduler still runs"),
                                 ("echo inactive; exit 3", listed(scheduler), "its scheduler still runs"),
                                 ("echo inactive; exit 3", "exit 1", "its scheduler can't be seen stopped")):
            with self.subTest(active=active, ls=ls):
                self.assertEqual(run(active, ls), (False, f"{said}: nothing was installed"))
        self.assertIn("hc ls", read(asked), "the recorded core was asked")
        os.remove(self.R.current)
        self.assertEqual(run(unknown, listed(""), booted=False), (True, "done"), "a first install goes on")

    def test_a_child_whose_install_failed_leaves_a_failed_release_stopped(self):
        """The child's `finally` (cmd_child) goes through start_safe: an install that failed with no release that
        passed doctor leaves the channel stopped, and its outcome says so."""
        from shepherdr_task import channel_run
        self.release("d", healthy=False, age=2)
        channel_install.point(self.R, "d")
        channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root}), \
                mock.patch.object(channel_run, "stop_both", lambda r, **kw: None), \
                mock.patch.object(channel_run, "boot", lambda r: None), \
                mock.patch.object(channel_run, "start_both", side_effect=AssertionError("started d")), \
                mock.patch.object(channel_run, "install", return_value=(1, "health failed")):
            channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))
        u = json.loads(read(channel_run.outcome_path(self.root)))
        self.assertEqual(u["state"], "failed")
        self.assertTrue(u["started"][0].startswith("nothing started: d didn't pass"), u)

    def test_a_child_that_raises_before_the_installer_says_why_in_its_outcome_and_log(self):
        """Incident 2026-12-06 (the install step): inside the execution boundary the unit's folder is read-only, so the
        boot guard's write raised before the installer opened its log, and the outcome said failed with no code, no
        tail and no log. Any exception in the child is now the outcome's tail, in its words, and the log exists."""
        from shepherdr_task import channel_run
        self.release("a", age=1)
        channel_install.point(self.R, "a")
        channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})
        drop_in = self.R.unit + ".d"
        os.makedirs(drop_in, exist_ok=True)
        os.chmod(drop_in, 0o555)                    # what the wall makes of it: the guard can't write there
        self.addCleanup(os.chmod, drop_in, 0o755)
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root, "HOME": self.home}), \
                mock.patch.object(channel_run, "stop_both", side_effect=AssertionError("stopped")), \
                mock.patch.object(channel_run, "install", side_effect=AssertionError("installed")), \
                mock.patch.object(channel_run, "start_safe", lambda r, **kw: ["a stays as it is"]):
            channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))
        u = json.loads(read(channel_run.outcome_path(self.root)))
        self.assertEqual(u["state"], "failed")
        self.assertIn("Permission denied", u["tail"])
        self.assertIn("failed-release.conf", u["tail"])
        self.assertEqual(u["started"], ["a stays as it is"])
        self.assertIn("Permission denied", read(u["log"]))      # the log is there, and says the same

    def test_the_childs_environment_has_the_runtime_folder_systemctl_and_hc_look_in(self):
        """A caller with no XDG_RUNTIME_DIR (a run started where it isn't set) still gives the child the one
        `systemctl --user` and hc find their sockets in."""
        from shepherdr_task import channel_run
        run = os.path.join(self.home, "run-user")
        os.makedirs(run)
        got = channel_run.child_env(self.root, {"PATH": "/usr/bin", "HOME": self.home})
        user_run = f"/run/user/{os.getuid()}"            # Linux's own, when this machine has it
        self.assertEqual(got.get("XDG_RUNTIME_DIR"), user_run if os.path.isdir(user_run) else None)
        got =channel_run.child_env(self.root, {"PATH": "/usr/bin", "HOME": self.home, "XDG_RUNTIME_DIR": run})
        self.assertEqual(got["XDG_RUNTIME_DIR"], run)

    def test_a_start_that_raises_after_the_install_still_ends_in_an_outcome(self):
        from shepherdr_task import channel_run
        channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})

        def boom(r, **kw):
            raise OSError("no bus")
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root, "HOME": self.home}), \
                mock.patch.object(channel_run, "stop_both", lambda r, **kw: None), \
                mock.patch.object(channel_run, "boot", lambda r: None), \
                mock.patch.object(channel_run, "start_safe", boom), \
                mock.patch.object(channel_run, "install", return_value=(0, "done")):
            channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))
        u = json.loads(read(channel_run.outcome_path(self.root)))
        self.assertEqual(u["state"], "failed")      # the installer went through, but both aren't seen started
        self.assertIn("no bus", u["tail"])
        self.assertIn("no bus", " ".join(u["started"]))
        self.assertIn("no bus", read(u["log"]))

    def test_a_log_folder_that_cant_be_written_still_gives_the_outcome_a_log_and_words(self):
        from shepherdr_task import channel_run
        channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})
        installs = os.path.join(self.root, "state", "installs")
        os.makedirs(installs, exist_ok=True)
        os.chmod(installs, 0o555)
        self.addCleanup(os.chmod, installs, 0o755)
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root, "HOME": self.home, "TMPDIR": self.home}), \
                mock.patch.object(channel_run.tempfile, "tempdir", self.home), \
                mock.patch.object(channel_run, "stop_both", side_effect=OSError("no systemctl")), \
                mock.patch.object(channel_run, "start_safe", lambda r, **kw: []):
            channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))
        u = json.loads(read(channel_run.outcome_path(self.root)))
        self.assertEqual(u["state"], "failed")
        self.assertIn("no systemctl", u["tail"])
        self.assertTrue(os.path.isfile(u["log"]) and not u["log"].startswith(installs))
        self.assertIn("no systemctl", read(u["log"]))
        os.remove(u["log"])

    def test_an_install_never_starts_while_the_channel_isnt_seen_stopped(self):
        """#846's must-keep 1: `current` moves only after a confirmed stop. The runner's own stop before an install is
        confirmed too: a service or scheduler that still runs, or can't be seen stopped, means nothing is installed, and
        the outcome says so in words."""
        from shepherdr_task import channel_run
        self.release("a", age=1)
        channel_install.point(self.R, "a")
        channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})
        asked = []
        os.makedirs(os.path.dirname(self.R.unit), exist_ok=True)
        open(self.R.unit, "w").close()      # an installed channel: its unit is there to stop
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root, "HOME": self.home}), \
                mock.patch.object(channel_run, "stop_both",
                                  lambda r, **kw: asked.append(kw) or "its scheduler can't be seen stopped"), \
                mock.patch.object(channel_run, "boot", side_effect=AssertionError("booted")), \
                mock.patch.object(channel_run, "install", side_effect=AssertionError("installed")), \
                mock.patch.object(channel_run, "start_safe", lambda r, **kw: ["a stays as it is"]):
            channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))
        self.assertTrue(asked[0].get("confirm"), asked)
        with open(self.p(UNIT + ".d", "failed-release.conf")) as f:     # the boot guard is in before any installer runs
            self.assertEqual(f.read(), f"[Unit]\nConditionPathExists=!{self.root}/current/.failed\n")
        u = json.loads(read(channel_run.outcome_path(self.root)))
        self.assertEqual(u["state"], "failed")
        self.assertIn("its scheduler can't be seen stopped", u["tail"])
        self.assertIn("nothing was installed", u["tail"])
        self.assertEqual(self.R.current_id(), "a")

    def test_current_moves_only_after_a_seen_stop_whoever_moves_it(self):
        """Review round 3: `point` is the one mover of current: on the real home it stops both and sees them stopped
        first, so a recovery that started a release can't be followed by a switch to the candidate while it runs."""
        from shepherdr_task import channel_run
        self.release("a", age=1)
        self.release("c", age=2)
        channel_install.point(self.R, "a")
        self.R.real = True
        order = []
        with mock.patch.object(channel_run, "stop_both", lambda root, **kw: order.append(kw) or "its service still runs"):
            with self.assertRaises(channel_install.Refused) as e:
                channel_install.point(self.R, "c")
        self.assertEqual((self.R.current_id(), order), ("a", [{"timeout": None, "confirm": True}]))
        self.assertIn("its service still runs", str(e.exception))
        with mock.patch.object(channel_run, "stop_both", lambda root, **kw: None):
            channel_install.point(self.R, "c")
        self.assertEqual(self.R.current_id(), "c")

    def test_a_legacy_failed_record_with_no_current_is_recovered(self):
        """Review round 3: #901 wrote `failed` as one id; with no `current` yet, recovery doesn't crash on it."""
        self.R.save(dict(self.R.record(), failed="abc"))
        self.assertEqual(channel_install.recover(self.R), [])

    def test_one_that_fails_its_health_goes_back_to_the_last_healthy(self):
        self.release("a", age=1)
        self.release("b", healthy=False, age=2)
        channel_install.point(self.R, "b")
        with mock.patch.object(channel_install, "health", return_value=(False, "no answer")), \
                mock.patch.object(channel_install, "service") as svc:
            notes = channel_install.recover(self.R)
        self.assertEqual(self.R.current_id(), "a")
        self.assertFalse(self.R.healthy("b"))
        self.assertIn(mock.call(self.R, "restart"), svc.call_args_list, "both started again on the healthy one")
        self.assertTrue(any("back on a" in n for n in notes), notes)

    def test_a_failed_activation_goes_back_only_after_a_confirmed_stop(self):
        """Review of 46563a1, #846's must-keep 1 in the activation: the candidate was restarted, so it may be running.
        current moves back to the way back only once both its service and its scheduler are seen stopped; one that can't
        be seen stopped leaves current where it was, and says so."""
        self.release("a", age=1)
        self.release("b", healthy=False, age=2)
        channel_install.point(self.R, "b")
        from shepherdr_task import channel_run
        order, stops = [], ["its service still runs", None]
        self.R.real = True
        with mock.patch.object(channel_install, "health", return_value=(False, "no answer")), \
                mock.patch.object(channel_install, "service", lambda r, act: order.append(act)), \
                mock.patch.object(channel_run, "stop_both", lambda root, **kw: order.append("stop") or stops.pop(0)):
            with self.assertRaises(channel_install.Refused) as e:       # it ends the run: nothing goes on after it
                channel_install.activate(self.R, "b")
            self.assertEqual((self.R.current_id(), order), ("b", ["restart", "stop"]))
            self.assertIn("its service still runs", str(e.exception))
            self.assertIn("nothing was installed", str(e.exception))
            ok, why = channel_install.activate(self.R, "b")
        self.assertEqual((ok, self.R.current_id()), (False, "a"))
        self.assertEqual(order[2:], ["restart", "stop", "restart"], "stopped, then pointed, then started")

    def test_an_unconfirmed_stop_in_recovery_ends_the_install_before_current_moves(self):
        """Review round 2: recover finishes a release current names, and its failed activation can't be seen stopped:
        the install stops there (a Refused through recover), never going on to switch current to the new release."""
        from shepherdr_task import channel_run
        self.release("a", age=1)
        self.release("b", healthy=False, age=2)
        channel_install.point(self.R, "b")
        self.R.real = True
        with mock.patch.object(channel_install, "health", return_value=(False, "no answer")), \
                mock.patch.object(channel_install, "service"), \
                mock.patch.object(channel_run, "stop_both", lambda root, **kw: "its service still runs"), \
                self.assertRaises(channel_install.Refused):
            channel_install.recover(self.R)
        self.assertEqual(self.R.current_id(), "b")

    def data_on(self, n):
        w = layout.Where(home=self.home, env={layout.ROOT_VAR: self.root})
        os.makedirs(os.path.dirname(w.layout_file), exist_ok=True)
        with open(w.layout_file, "w") as f:
            f.write(str(n))

    def test_a_failed_activation_never_goes_back_to_code_older_than_the_data(self):
        """b moved the data to a newer layout, then failed its health: a is too old for that data, so current stays on
        b (which knows it) and says why, instead of starting a on data it can't read."""
        self.release("a", age=1, knows=layout.LAYOUT)
        self.release("b", healthy=False, age=2, knows=layout.LAYOUT + 1)
        self.data_on(layout.LAYOUT + 1)
        channel_install.point(self.R, "b")
        with mock.patch.object(channel_install, "health", return_value=(False, "no answer")), \
                mock.patch.object(channel_install, "service"):
            ok, why = channel_install.activate(self.R, "b")
        self.assertFalse(ok)
        self.assertEqual(self.R.current_id(), "b")
        self.assertIn("newer than", why)

    def test_health_needs_the_scheduler_too(self):
        """On the real home a release is healthy only when its service answers on its own core and its scheduler runs
        (or isn't needed yet): the first scheduled install can't be marked healthy with its scheduler down."""
        self.release("a")
        channel_install.point(self.R, "a")
        self.R.real = True
        from shepherdr_task import channel_core
        with mock.patch.object(channel_install, "answers", return_value=(True, None)), \
                mock.patch.object(channel_core, "scheduler", return_value=(False, "its scheduler didn't start: x")):
            self.assertEqual(channel_install.health(self.R, "a"), (False, "its scheduler didn't start: x"))
        with mock.patch.object(channel_install, "answers", return_value=(True, None)), \
                mock.patch.object(channel_core, "scheduler", return_value=(True, "its scheduler is running")):
            self.assertEqual(channel_install.health(self.R, "a"), (True, None))

    def test_recovery_never_goes_back_to_code_older_than_the_data(self):
        self.release("a", age=1, knows=layout.LAYOUT)
        self.release("b", complete=False, healthy=False, age=2, knows=layout.LAYOUT + 1)
        self.data_on(layout.LAYOUT + 1)
        channel_install.point(self.R, "b")
        with mock.patch.object(channel_install, "service"):
            notes = channel_install.recover(self.R)
        self.assertEqual(self.R.current_id(), "b")
        self.assertTrue(any("newer than" in n for n in notes), notes)

    def test_current_on_an_incomplete_release_goes_back(self):
        self.release("a", age=1)
        self.release("b", complete=False, healthy=False, age=2)
        channel_install.point(self.R, "b")
        channel_install.recover(self.R)
        self.assertEqual(self.R.current_id(), "a")

    def test_the_switch_is_one_rename(self):
        self.release("a", age=1)
        self.release("b", age=2)
        channel_install.point(self.R, "a")
        seen = []
        real = os.replace
        with mock.patch.object(channel_install.os, "replace", side_effect=lambda s, d: (seen.append(d), real(s, d))):
            channel_install.point(self.R, "b")
        self.assertEqual(seen, [self.R.current])
        self.assertEqual(self.R.current_id(), "b")
        self.assertFalse([n for n in os.listdir(self.root) if n.startswith(".current")])


class TemplatesSafeFromStablesRename(Home):
    """Stable's rename pass rewrites old names in every template of herdr-core's folder: Insiders' must come through it
    unchanged, edited ones too, checked before current moves (an old name rewritten would only modernise a word, but
    the install refuses it all the same, so a template never changes under a running Insiders)."""

    def test_stables_rename_pass_leaves_every_insiders_template_unchanged(self):
        self.install()
        tpl = self.p(TPL)
        before = {n: read(os.path.join(tpl, n)) for n in os.listdir(tpl) if n.startswith("insiders-")}
        self.assertEqual(len(before), 3)
        from shepherdr_task import rename
        c = rename.Ctx(home=self.home, state=self.p("state"), hc=False, cli=False, env={"SHEPHERDR_TASK_STORE": self.p("s")})
        rename.step_templates(c, set())
        after = {n: read(os.path.join(tpl, n)) for n in os.listdir(tpl) if n.startswith("insiders-")}
        self.assertEqual(after, before)
        # (Stable's own, with an old name, is rewritten: the pass ran)
        self.assertIn("old name: shepherdr-task.", read(os.path.join(tpl, "worker.md")))

    def test_insiders_templates_name_insiders_own_templates(self):
        """A worker's template tells it to give its reviewer the reviewer template: Insiders' says insiders-reviewer.md."""
        self.install()
        worker = read(self.p(TPL, "insiders-worker.md"))
        self.assertIn("herdr-core/templates/insiders-reviewer.md", worker)
        self.assertNotIn("herdr-core/templates/reviewer.md", worker)
        self.assertIn("herdr-core/templates/reviewer.md", read(os.path.join(ROOT, "templates", "worker.md")))

    def test_an_edited_insiders_template_with_an_old_name_stops_the_switch(self):
        self.install()
        first = self.current()
        with open(self.p(TPL, "insiders-reviewer.md"), "a") as f:
            f.write(f"\nRun {OLD} status first.\n")
        src = tempfile.mkdtemp(prefix="shep-src-")
        self.addCleanup(shutil.rmtree, src, True)
        tree = os.path.join(src, "s")
        shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".private"))
        with open(os.path.join(tree, "service", "main.ts"), "a") as f:
            f.write("\n// next\n")
        r = self.install("--source", tree, ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("insiders-reviewer.md would be rewritten by Stable's rename pass", r.stderr)
        self.assertEqual(self.current(), first, "nothing was switched")


class Allow(Home):
    """`shepherdr insiders allow "<schedule>"`: person-only, from Stable's store read only, makes the root."""

    def setUp(self):
        super().setUp()
        self.proj = self.p("notes")
        os.makedirs(self.proj)
        subprocess.run(["git", "init", "-q", self.proj], check=True)
        sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
        self.store = self.p("stable-tasks")
        os.makedirs(self.store)
        from shepherdr_task.store import slug_of
        self.list = os.path.join(self.store, slug_of(os.path.realpath(self.proj)) + ".json")
        with open(self.list, "w") as f:
            json.dump({"folder": os.path.realpath(self.proj), "prefix": "NT",
                       "automations": [{"id": "a1", "title": "Install each merge"}],
                       "tasks": [{"id": 7, "automation": "a1", "state": "running"}, {"id": 8, "state": "running"},
                                 {"id": 9, "automation": "a1", "state": "done"}]}, f)
        # the person's own terminal, as a fake process table (caller.py takes one only off the live home)
        self.person = os.path.join(self.home, "proc")
        fake_proc(self.person, [(4000, "python3", {}), (3999, "bash", {"TERM": "xterm"}), (3000, "sshd", None)])
        self.env = env_for(self.home, SHEPHERDR_CHANNEL_STABLE_STORE=self.store, SHEPHERDR_CALLER_PROC=self.person)

    def allow(self, *args, env=None):
        return subprocess.run([sys.executable, SHEPHERDR, "insiders", "allow", *args, "--folder", self.proj, "--root", self.home],
                              capture_output=True, text=True, env=env or self.env, stdin=subprocess.DEVNULL)

    def test_the_person_allows_a_schedule_and_the_root_is_made(self):
        before = read(self.list)
        os.chmod(self.list, 0o444)
        r = self.allow("Install each merge")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(layout.marker(self.root), "insiders")
        rows = json.loads(read(self.r("config", "install-allow.json")))["schedules"]
        self.assertEqual([(x["folder"], x["schedule"]) for x in rows], [(os.path.realpath(self.proj), "a1")])
        self.assertEqual(read(self.list), before, "Stable's list is only read")

    def test_an_agents_terminal_is_refused(self):
        for var in ("SHEPHERDR_GUARD_SESSION", "SHEPHERDR_GUARD_LIVE", "HC_TERMINAL_ID"):
            r = self.allow("Install each merge", env=dict(self.env, **{var: "x"}))
            self.assertEqual(r.returncode, 77, var)
        self.assertFalse(os.path.exists(self.root))

    def test_an_agent_above_the_shell_is_refused_by_process_ancestry(self):
        """No agent variable in the calling shell, but herdr-core, an agent's CLI or an agent's terminal above it:
        refused all the same, and nothing written."""
        for above in ([(3998, "herdr-core", {})], [(3998, "claude", {})], [(3998, "bash", {"HC_TERMINAL_ID": "t9"})],
                      [(3998, "node", {"SHEPHERDR_GUARD_LIVE": "shepherdr"})]):
            fake = os.path.join(self.home, f"proc-{above[0][1]}-{len(os.listdir(self.home))}")
            fake_proc(fake, [(4000, "python3", {}), (3999, "bash", {})] + above + [(3000, "sshd", None)])
            r = self.allow("Install each merge", env=dict(self.env, SHEPHERDR_CALLER_PROC=fake))
            self.assertEqual(r.returncode, 77, (above, r.stderr))
            self.assertIn("only the person", r.stderr)
        self.assertFalse(os.path.exists(self.root))

    def test_a_caller_that_cant_be_told_is_refused(self):
        """Its processes can't be read (no process table, a broken chain): refused, as it can't be told."""
        from shepherdr_task import caller
        for fake in (os.path.join(self.home, "no-proc"), self.half()):
            r = self.allow("Install each merge", env=dict(self.env, SHEPHERDR_CALLER_PROC=fake))
            self.assertEqual(r.returncode, 77, r.stderr)
            self.assertIn("can't be told", r.stderr)
        self.assertFalse(os.path.exists(self.root))
        # on the live home a fake table is never taken: the real one is read
        # (only where this test's own processes are in the kernel's first pid namespace: in a container, the self-hosted
        # runner's, chain() is None by design, caller.py's docstring)
        if os.readlink("/proc/self/ns/pid") == caller.PID_INIT_NS:
            self.assertIsNotNone(caller.chain())
        read_from = []
        with mock.patch.object(caller, "chain", lambda proc="/proc", pid=None: read_from.append(proc) or []):
            self.assertIsNone(caller.agent_caller(env={caller.PROC_VAR: self.person}, live=True))
            self.assertIsNone(caller.agent_caller(env={caller.PROC_VAR: self.person}, live=False))
        self.assertEqual(read_from, ["/proc", self.person])

    def half(self):
        fake = os.path.join(self.home, "proc-half")
        fake_proc(fake, [(4000, "python3", {}), (3999, "bash", {})])
        shutil.rmtree(os.path.join(fake, "3999"))   # its parent ended mid-read: the chain is broken
        return fake

    def test_an_unknown_schedule_is_refused(self):
        r = self.allow("Nope")
        self.assertEqual(r.returncode, 1)
        self.assertIn("No schedule called", r.stderr)

    def test_the_runner_checks(self):
        self.assertEqual(self.allow("Install each merge").returncode, 0)
        from shepherdr_task import channel_run
        from shepherdr_task.base import Fail
        from shepherdr_task.store import slug_of
        key = f"{slug_of(os.path.realpath(self.proj))}#7"
        with mock.patch.dict(os.environ, {"SHEPHERDR_CHANNEL_STABLE_STORE": self.store}):
            self.assertEqual(channel_run.check_run(self.root, "7", self.proj, env={"SHEPHERDR_BROWSER_TASK": key}), (key, "a1"))
            for ref, env, words in (("7", {"SHEPHERDR_BROWSER_TASK": "other#1"}, "own terminal"),
                                    ("8", {"SHEPHERDR_BROWSER_TASK": key[:-1] + "8"}, "let install"),
                                    ("9", {"SHEPHERDR_BROWSER_TASK": key[:-1] + "9"}, "done")):
                with self.assertRaises(Fail) as e:
                    channel_run.check_run(self.root, ref, self.proj, env=env)
                self.assertIn(words, str(e.exception))
        os.remove(self.r("config", "install-allow.json"))
        with mock.patch.dict(os.environ, {"SHEPHERDR_CHANNEL_STABLE_STORE": self.store}), self.assertRaises(Fail):
            channel_run.check_run(self.root, "7", self.proj, env={"SHEPHERDR_BROWSER_TASK": key})

    def runner(self, *args, key=None):
        """The candidate's runner as the pipeline calls it (tools/sync/install.py): its own terminal, the channel named,
        in this home (Stable's list named as Stable's store names it there: the folder under the home)."""
        slug = os.path.relpath(os.path.realpath(self.proj), os.path.realpath(self.home)).replace("/", "-")
        shutil.copy(self.list, os.path.join(self.store, slug + ".json"))
        env = env_for(self.home, HOME=os.path.realpath(self.home), SHEPHERDR_CHANNEL_STABLE_STORE=self.store,
                      SHEPHERDR_BROWSER_TASK=key or f"{slug}#7")
        return subprocess.run([sys.executable, TASK_CLI, "update-shepherdr", "7", "--channel", "insiders", "--source", ROOT,
                               "--folder", self.proj, *args, "--json"], capture_output=True, text=True, env=env,
                              stdin=subprocess.DEVNULL, timeout=60)

    def test_the_runner_answers_the_pipeline(self):
        """--check says whether this run may ask (nothing written); --status says how the last install went, its
        times in ms as Stable's runner says them."""
        self.assertEqual(self.allow("Install each merge").returncode, 0)
        r = self.runner("--check")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(self.r("state", "install-outcome.json")))
        r = self.runner("--check", key="other#1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("own terminal", r.stderr + r.stdout)
        from shepherdr_task import channel_run
        at = int(time.time() * 1000)
        channel_run._write(channel_run.outcome_path(self.root), {"state": "ok", "at": at, "done_at": at + 5, "release": "abc"})
        r = self.runner("--status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1])["at"], at)

    def test_the_child_starts_both_again_also_when_the_install_failed(self):
        layout.write_marker(self.root, "insiders")
        from shepherdr_task import channel_run
        channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})
        calls = []
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root}), \
                mock.patch.object(channel_run, "stop_both", lambda r, **kw: calls.append("stop")), \
                mock.patch.object(channel_run, "boot", lambda r: calls.append("boot")), \
                mock.patch.object(channel_run, "start_both", lambda r: calls.append("start") or []), \
                mock.patch.object(channel_run, "install", side_effect=RuntimeError("half")):
            channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))    # its words are the outcome's: nothing to raise to
        self.assertEqual(calls, ["stop", "boot", "start"])
        u = json.loads(read(channel_run.outcome_path(self.root)))
        self.assertEqual(u["state"], "failed")
        self.assertIn("RuntimeError: half", u["tail"])

    def test_a_runner_that_died_mid_install_ends_as_failed(self):
        """A reboot or a killed runner leaves the outcome "running" with no one to finish it: the next --status says
        failed and starts both again, so the pipeline's rollback asks for the last healthy release (whose install
        recovers the root first) instead of waiting on it for ever."""
        layout.write_marker(self.root, "insiders")
        from shepherdr_task import channel_run
        gone = subprocess.Popen(["true"])
        gone.wait()
        args = types.SimpleNamespace(channel="insiders", source=ROOT, status=True, json=True, id="7", folder=None,
                                     check=False, no_wait=False)
        calls = []
        with mock.patch.dict(os.environ, {layout.ROOT_VAR: self.root}), \
                mock.patch.object(channel_run, "start_both",
                                  lambda r, wait=45, deadline=None: calls.append((r, wait, deadline is not None,
                                                                 json.loads(read(channel_run.outcome_path(r)))["state"]))
                                  or ["its service started", "its scheduler is running"]):
            channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1", "pid": gone.pid,
                                                                     "at": channel_run.now_ms()})
            with contextlib.redirect_stdout(io.StringIO()) as said:
                channel_run.cmd_update(args)
            self.assertIn('"failed"', said.getvalue())
            u = json.loads(read(channel_run.outcome_path(self.root)))
            self.assertEqual(u["state"], "failed")
            self.assertIn("ended before it finished", u["tail"])
            self.assertIn("its service started; its scheduler is running", u["tail"])   # what start_both said it did
            # failed is written before anything starts (a stalled restart can't leave "running"), and the restart
            # takes one look, never waiting
            self.assertEqual(calls, [(self.root, 0, True, "failed")])
            # a live child is left alone
            channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1", "pid": os.getpid(),
                                                                     "at": channel_run.now_ms()})
            with mock.patch.object(channel_run, "child_alive", return_value=True), \
                    contextlib.redirect_stdout(io.StringIO()):
                channel_run.cmd_update(args)
            self.assertEqual(json.loads(read(channel_run.outcome_path(self.root)))["state"], "running")
            self.assertEqual(len(calls), 1)

    def test_the_childs_environment_has_only_the_channels_core(self):
        layout.write_marker(self.root, "insiders")
        from shepherdr_task import channel_run
        e = channel_run.child_env(self.root, {"PATH": "/usr/bin", "HC_SESSION": "shepherdr", "HC_SOCKET": "/x.sock",
                                              "HC_TERMINAL_ID": "t1", "SHEPHERDR_GUARD_SESSION": "shepherdr",
                                              "SHEPHERDR_BROWSER_TASK": "k#1"})
        self.assertEqual(e["HC_SESSION"], "shepherdr-insiders")
        self.assertEqual(e[layout.ROOT_VAR], self.root)
        for k in ("HC_SOCKET", "HC_TERMINAL_ID", "SHEPHERDR_GUARD_SESSION", "SHEPHERDR_BROWSER_TASK"):
            self.assertNotIn(k, e)
        self.assertTrue(e["PATH"].startswith(self.r("bin") + ":"))


class OwnCore(Home):
    """channel_core: the checks before any herdr-core call, and the first boot's record."""

    def setUp(self):
        super().setUp()
        layout.write_marker(self.root, "insiders")
        self.env = {"HC_SESSION": "shepherdr-insiders", "XDG_CONFIG_HOME": self.p(".config"),
                    "XDG_STATE_HOME": self.p(".local/state"), "XDG_RUNTIME_DIR": self.p("run")}

    def test_a_pinned_socket_is_refused(self):
        """The key bare or quoted (TOML's same key), even with the channel's own core recorded and answering: the
        runner's calls and the core's start are refused; a socket key in a table is no pin."""
        from shepherdr_task import channel_core, channel_run
        self.recorded("core-1")
        os.makedirs(self.p(".config/herdr-core"), exist_ok=True)
        for pin in ('socket = "/run/one.sock"', '"socket" = "/run/stable.sock"', "'socket' = '/run/stable.sock'"):
            with open(self.p(".config/herdr-core/config.toml"), "w") as f:
                f.write(f"# herdr-core\n{pin}\n[other]\n")
            self.assertIn("pins every session's socket", channel_core.problem(self.root, self.env, self.home), pin)
            with self.assertRaises(layout.RootRefused):
                channel_core.start(self.root, self.env, self.home)
            with mock.patch.dict(os.environ, dict(self.env, **{layout.ROOT_VAR: self.root})), \
                    mock.patch.object(channel_run.subprocess, "run") as ran, self.assertRaises(layout.RootRefused):
                channel_run.stop_both(self.root)
            ran.assert_not_called()
        with open(self.p(".config/herdr-core/config.toml"), "w") as f:
            f.write('[other]\nsocket = "/run/one.sock"\n')
        self.assertIsNone(channel_core.problem(self.root, self.env, self.home))

    def test_a_terminal_of_the_channels_own_core_passes(self):
        """An agent in Insiders' own core has its terminal's variables, naming that core's socket: its calls reach
        Insiders' core, so they pass; a terminal of another core (Stable's socket) is refused."""
        from shepherdr_task import channel_core
        self.recorded("core-1")
        own = os.path.join(self.env["XDG_RUNTIME_DIR"], "herdr-core", "shepherdr-insiders.sock")
        stable = os.path.join(self.env["XDG_RUNTIME_DIR"], "herdr-core", "shepherdr.sock")
        self.assertIsNone(channel_core.problem(self.root, dict(self.env, HC_TERMINAL_ID="t1", HC_TERMINAL_SOCKET=own), self.home))
        self.assertIn("the caller's herdr-core", channel_core.problem(
            self.root, dict(self.env, HC_TERMINAL_ID="t1", HC_TERMINAL_SOCKET=stable), self.home))

    def recorded(self, cid):
        from shepherdr_task import channel_core
        d = self.p(".local/state/herdr-core/shepherdr-insiders")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "core.json"), "w") as f:
            json.dump({"id": cid}, f)
        os.makedirs(self.r("state"), exist_ok=True)
        with open(channel_core.record_path(self.root), "w") as f:
            json.dump({"id": cid}, f)

    def test_the_runner_checks_the_core_before_its_first_call(self):
        """The runner stops nothing and calls no herdr-core when its calls could reach another core: the install
        then fails with why, and the service never runs on Stable's core."""
        from shepherdr_task import channel_run
        os.makedirs(self.p(".config/herdr-core"), exist_ok=True)
        with open(self.p(".config/herdr-core/config.toml"), "w") as f:
            f.write('socket = "/run/one.sock"\n')
        with mock.patch.dict(os.environ, dict(self.env, **{layout.ROOT_VAR: self.root})), \
                mock.patch.object(channel_run.subprocess, "run") as ran, self.assertRaises(layout.RootRefused) as e:
            channel_run.stop_both(self.root)
        self.assertIn("pins every session's socket", str(e.exception))
        self.assertEqual(ran.call_args_list, [])

    def test_the_first_install_boots_the_core_before_the_install(self):
        """No core recorded yet: the runner boots it (core-start's checks) before the candidate's installer, whose
        activation needs the service on its own core; then the service and scheduler start again."""
        from shepherdr_task import channel_core, channel_run
        channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1"})
        order = []
        with mock.patch.dict(os.environ, dict(self.env, **{layout.ROOT_VAR: self.root})), \
                mock.patch.object(channel_run, "stop_both", lambda r, **kw: order.append("stop")), \
                mock.patch.object(channel_core, "start", lambda root, **k: order.append("core") or "Started the core"), \
                mock.patch.object(channel_run, "install", lambda root, src, log: order.append("install") or (0, "")), \
                mock.patch.object(channel_run, "start_both", lambda r: order.append("start") or ["its service started"]):
            channel_run.cmd_child(mock.Mock(run="k#1", source=ROOT))
        self.assertEqual(order, ["stop", "core", "install", "start"])
        u = json.loads(read(channel_run.outcome_path(self.root)))
        self.assertEqual(u["started"], ["Started the core", "its service started"])

    def test_starting_both_from_another_terminal_runs_in_the_channels_environment_and_says_what_it_did(self):
        """--status settling a dead runner from a Stable run's terminal: the service and scheduler are started in the
        channel's own environment, as the detached runner's, and the outcome says what really happened: a scheduler
        that wasn't started is never reported as started."""
        from shepherdr_task import channel_core, channel_run
        self.recorded("core-1")
        stable = os.path.join(self.env["XDG_RUNTIME_DIR"], "herdr-core", "shepherdr.sock")
        caller = dict(self.env, HC_SESSION="shepherdr", SHEPHERDR_SESSION="shepherdr", HC_TERMINAL_ID="t9",
                      HC_TERMINAL_SOCKET=stable, **{layout.ROOT_VAR: self.root})
        seen = {}
        def sched(root, env=None, home=None, wait=45, **k):
            seen.update(env)
            return False, "its scheduler didn't start: no room"
        with mock.patch.dict(os.environ, caller, clear=True), \
                mock.patch.object(channel_run.subprocess, "run", return_value=mock.Mock(returncode=0, stderr="")), \
                mock.patch.object(channel_core, "scheduler", sched):
            said = channel_run.start_both(self.root)
        self.assertEqual(seen["HC_SESSION"], "shepherdr-insiders")
        self.assertEqual(seen["SHEPHERDR_SESSION"], "shepherdr-insiders")
        self.assertNotIn("HC_TERMINAL_ID", seen)
        self.assertNotIn("HC_TERMINAL_SOCKET", seen)
        self.assertEqual(said, ["its service started", "its scheduler didn't start: no room"])

    def fake_release(self, answer, code="h1"):
        """<root>/bin/shepherdr-task answering `scheduler --ensure --json` with answer (its calls logged), and a release
        whose shepherdr-task says its code's hash is code and its store is <root>/store."""
        os.makedirs(self.r("bin"), exist_ok=True)
        log = self.r("calls")
        with open(self.r("answer"), "w") as f:
            f.write(json.dumps(answer))
        with open(self.r("bin", "shepherdr-task"), "w") as f:
            f.write(f'#!/bin/sh\necho "$HC_SESSION $*" >> "{log}"\ncat "{self.r("answer")}"\n')
        os.chmod(self.r("bin", "shepherdr-task"), 0o755)
        pkg = self.r("releases", "a", "mods", "tasks", "bin", "shepherdr_task")
        os.makedirs(pkg, exist_ok=True)
        os.makedirs(self.r("entry"), exist_ok=True)
        self.entry = fake_scheduler.make_entry(self.r("entry"), seconds=60)      # the release's own entry point
        for name, text in (("__init__.py", ""), ("base.py", f"STORE = {self.r('store')!r}\nENTRY = {self.entry!r}\n"),
                           ("scheduler.py", f"def script_hash():\n    return {code!r}\n")):
            with open(os.path.join(pkg, name), "w") as f:
                f.write(text)
        if not os.path.lexists(self.r("current")):
            os.symlink("releases/a", self.r("current"))
        os.makedirs(self.r("store"), exist_ok=True)
        return log

    def scheduler_record(self, pid, code):
        with open(self.r("store", ".scheduler.json"), "w") as f:
            json.dump({"pid": pid, "hash": code}, f)

    def test_the_scheduler_check(self):
        """channel_core.scheduler: ok when nothing needs it yet, or when the scheduler's own record names a live
        scheduler on the release's code; hc taking the launch isn't enough. Not ok, with why, when the core doesn't
        check out (nothing asked then), it couldn't start, it isn't running, or it runs older code."""
        from shepherdr_task import channel_core
        log = self.fake_release({"running": True, "started": True, "needed": True})
        ok, words = channel_core.scheduler(self.root, self.env, self.home, wait=0)
        self.assertFalse(ok)
        self.assertIn("never started", words)
        self.assertFalse(os.path.exists(log))
        self.recorded("core-1")
        # hc took the launch, but no scheduler ever wrote its record
        self.assertEqual(channel_core.scheduler(self.root, self.env, self.home, wait=0),
                         (False, "its scheduler isn't running: hc took the launch, but no live scheduler wrote its record"))
        self.assertEqual(read(log).split(), ["shepherdr-insiders", "scheduler", "--ensure", "--json"])
        live = fake_scheduler.start(self, 60, self.entry)
        self.scheduler_record(live.pid, "h1")
        self.assertEqual(channel_core.scheduler(self.root, self.env, self.home, wait=0),
                         (True, "its scheduler is running the release's code"))
        self.scheduler_record(live.pid, "h0")
        self.assertEqual(channel_core.scheduler(self.root, self.env, self.home, wait=0),
                         (False, "its scheduler still runs older code than the release's"))
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.scheduler_record(gone.pid, "h1")
        self.assertFalse(channel_core.scheduler(self.root, self.env, self.home, wait=0)[0])
        # one that starts while it waits is seen
        with mock.patch.object(channel_core.time, "sleep", lambda s: self.scheduler_record(live.pid, "h1")):
            self.assertTrue(channel_core.scheduler(self.root, self.env, self.home, wait=5, poll=0)[0])
        self.fake_release({"running": False, "started": False, "needed": False})
        self.assertEqual(channel_core.scheduler(self.root, self.env, self.home, wait=0),
                         (True, "nothing is at work yet: it needs no scheduler"))
        self.fake_release({"running": False, "needed": True, "note": "Couldn't start the scheduler: busy"})
        self.scheduler_record(gone.pid, "h1")
        ok, words = channel_core.scheduler(self.root, self.env, self.home, wait=0)
        self.assertFalse(ok)
        self.assertIn("busy", words)
        self.assertIn("Stable's live session", channel_core.scheduler(
            self.root, dict(self.env, SHEPHERDR_SESSION="shepherdr"), self.home, wait=0)[1])

    def test_the_last_look_at_the_scheduler_gets_what_is_left_of_the_time(self):
        """A dead runner's --status gives its restart 40 s: the scheduler check's last look (a hung `ps`) ends by that
        deadline, never 10 s past it."""
        from shepherdr_task import channel_core
        self.fake_release({"running": True, "needed": True})
        self.recorded("core-1")
        live = fake_scheduler.start(self, 60, self.entry)
        self.scheduler_record(live.pid, "h1")
        fake_bin = self.r("fake-ps")
        os.makedirs(fake_bin)
        with open(os.path.join(fake_bin, "ps"), "w") as f:
            f.write("#!/bin/sh\nexec sleep 30\n")
        os.chmod(os.path.join(fake_bin, "ps"), 0o755)
        began = time.monotonic()
        with mock.patch.dict(os.environ, {"PATH": fake_bin + os.pathsep + os.environ["PATH"]}):
            ok, words = channel_core.scheduler(self.root, self.env, self.home, wait=30, deadline=time.monotonic() + 3)
        self.assertLess(time.monotonic() - began, 6)
        self.assertFalse(ok)
        self.assertIn("couldn't be verified in the time left", words)
        self.assertNotIn("isn't running", words, "a look cut short isn't a stopped scheduler")

    def test_the_scheduler_check_is_stables_own(self):
        """A channel's health asks the one check Stable's install health asks (shepherdr-task's scheduler.record): what
        it says decides, with no second reader of the record."""
        from shepherdr_task import channel_core, scheduler
        self.fake_release({"running": True, "needed": True})
        self.recorded("core-1")
        asked = []
        def record(path, budget=10, entry=None):
            asked.append(path)
            return {"hash": "h1", "pid": 4321, "mtime": None, "alive": True, "ours": True, "cut": False}
        with mock.patch.object(scheduler, "record", record):
            self.assertEqual(channel_core.scheduler(self.root, self.env, self.home, wait=0),
                             (True, "its scheduler is running the release's code"))
        self.assertEqual(asked, [self.r("store", ".scheduler.json")])
        with mock.patch.object(scheduler, "record", lambda p, budget=10, entry=None: dict(record(p), alive=False, ours=False)):
            self.assertFalse(channel_core.scheduler(self.root, self.env, self.home, wait=0)[0])

    def test_a_dead_runners_restart_ends_inside_the_status_limit(self):
        """--status settling a dead runner: "failed" is written first, and every restart step ends inside SETTLE_S
        (the pipeline gives --status 60 s), whatever hangs: a step with no time left says so instead of running."""
        from shepherdr_task import channel_core, channel_run
        self.recorded("core-1")
        fake = self.p("fakebin")
        os.makedirs(fake, exist_ok=True)
        hang = os.path.join(fake, "hang")
        with open(hang, "w") as f:
            f.write("#!/bin/sh\nexec sleep 30\n")
        os.chmod(hang, 0o755)
        dead = subprocess.Popen(["true"])
        dead.wait()
        def settle(systemctl):
            with open(os.path.join(fake, "systemctl"), "w") as f:
                f.write(f"#!/bin/sh\n{systemctl}\n")
            os.chmod(os.path.join(fake, "systemctl"), 0o755)
            channel_run._write(channel_run.outcome_path(self.root), {"state": "running", "run": "k#1", "pid": dead.pid})
            began = time.monotonic()
            with mock.patch.dict(os.environ, dict(self.env, PATH=fake + os.pathsep + os.environ["PATH"],
                                                  **{layout.ROOT_VAR: self.root})), \
                    mock.patch.object(channel_run, "SETTLE_S", 2), \
                    mock.patch.object(channel_core, "problem", lambda *a, **k: None):
                u = channel_run.settle_dead(self.root)
            return time.monotonic() - began, u
        # the service hangs: it is cut off, and the scheduler isn't tried
        took, u = settle(f'exec "{hang}"')
        self.assertLess(took, 6)
        self.assertEqual(u["state"], "failed")
        self.assertEqual(u["started"], ["its service didn't answer in time",
                                        "its scheduler not tried: the status check's time ran out"])
        self.assertEqual(json.loads(read(channel_run.outcome_path(self.root)))["state"], "failed")
        # the service starts, the scheduler's command hangs: cut off too
        os.makedirs(self.r("bin"), exist_ok=True)
        os.symlink(hang, self.r("bin", "shepherdr-task"))
        took, u = settle("exit 0")
        self.assertLess(took, 6)
        self.assertEqual(u["started"], ["its service started", "its scheduler's check failed (TimeoutExpired)"])

    def test_a_callers_core_variable_is_refused(self):
        from shepherdr_task import channel_core
        self.assertIn("HC_TERMINAL_ID", channel_core.problem(self.root, dict(self.env, HC_TERMINAL_ID="t"), self.home))
        self.assertIn("HC_SESSION", channel_core.problem(self.root, dict(self.env, HC_SESSION="shepherdr"), self.home))

    def test_the_recorded_id_must_answer(self):
        from shepherdr_task import channel_core
        self.assertIn("never started", channel_core.problem(self.root, self.env, self.home))
        d = self.p(".local/state/herdr-core/shepherdr-insiders")
        os.makedirs(d)
        with open(os.path.join(d, "core.json"), "w") as f:
            json.dump({"id": "core-1"}, f)
        os.makedirs(self.r("state"), exist_ok=True)
        with open(channel_core.record_path(self.root), "w") as f:
            json.dump({"id": "core-1"}, f)
        self.assertIsNone(channel_core.problem(self.root, self.env, self.home))
        with open(os.path.join(d, "core.json"), "w") as f:
            json.dump({"id": "core-2"}, f)
        self.assertIn("a different core answers there", channel_core.problem(self.root, self.env, self.home))

    def test_the_start_environment_is_clean_and_resolved(self):
        """Only what the core needs, and the channel's own root, session and app home: every terminal, agent and
        reader the core starts inherits them, so none of them resolves Stable's store, commands or app home."""
        from shepherdr_task import channel_core
        e = channel_core.clean_env(self.root, dict(self.env, HC_SOCKET="/x", CLAUDE_CODE_CHILD_SESSION="1", PATH="/bin"), self.home)
        self.assertEqual(sorted(e), ["HC_SESSION", "HERDR_APP_HOME", "HOME", "LANG", "PATH", "SHEPHERDR_ROOT",
                                     "SHEPHERDR_SESSION", "USER", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME"])
        self.assertEqual((e["SHEPHERDR_ROOT"], e["SHEPHERDR_SESSION"], e["HERDR_APP_HOME"]),
                         (self.root, "shepherdr-insiders", layout.places(self.home, {layout.ROOT_VAR: self.root})["app_home"]))
        self.assertTrue(e["PATH"].startswith(self.r("bin") + ":"))
        self.assertEqual(e["XDG_STATE_HOME"], self.p(".local/state"))
        # the same three folders every later check reads
        self.assertEqual({k: v for k, v in e.items() if k.startswith("XDG_")}, channel_core.xdg(self.env, self.home))

    @unittest.skipUnless(os.environ.get("SHEPHERDR_REAL_CORE") == "1", "a real throwaway core (SHEPHERDR_REAL_CORE=1)")
    def test_first_boot_on_a_real_throwaway_core(self):
        from shepherdr_task import channel_core
        import harness
        run_dir = harness.short_dir()
        session = f"insproof{os.getpid()}"
        env = dict(self.env, XDG_RUNTIME_DIR=run_dir, SHEPHERDR_SESSION=session, HC_SESSION=session,
                   PATH=os.environ.get("PATH", ""))
        try:
            words = channel_core.start(self.root, env, self.home)
            self.assertIn("Started the core", words)
            self.assertIsNone(channel_core.problem(self.root, env, self.home))
            self.assertIn("already the channel's", channel_core.start(self.root, env, self.home))
        finally:
            subprocess.run(["hc", "server", "stop"], env=channel_core.clean_env(self.root, env, self.home), capture_output=True)


PROBE = """import json, sys
sys.path.insert(0, sys.argv[1])
from shepherdr_task import base, scheduler
own = scheduler.script_hash()
print(json.dumps({"entry": base.ENTRY, "live": base.LIVE_ENTRY, "own": own, "follow": scheduler.follow(own)}))
"""


class SchedulerFollowsCurrent(Home):
    """dmalis/shepherdr#848: a channel's scheduler is started as, and re-execs into, its release's entry through the
    root's `current`, so a switch of `current` moves it to the new release within one round; a scheduler an older
    release started by its own path is replaced by the next ensure. Stable's start path is as it was."""

    def release(self, rid, change=None):
        """<root>/releases/<rid>: a copy of this checkout's shepherdr-task and its package; change: one more line in
        its scheduler.py, so its code differs."""
        bin_ = self.r("releases", rid, "mods", "tasks", "bin")
        os.makedirs(bin_)
        shutil.copy(TASK_CLI, bin_)
        shutil.copytree(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task"),
                        os.path.join(bin_, "shepherdr_task"), ignore=shutil.ignore_patterns("__pycache__"))
        if change:
            with open(os.path.join(bin_, "shepherdr_task", "scheduler.py"), "a") as f:
                f.write(f"\n# {change}\n")
        return bin_

    def point(self, rid):
        if os.path.lexists(self.r("current")):
            os.remove(self.r("current"))
        os.symlink(os.path.join("releases", rid), self.r("current"))

    def probe(self, bin_):
        """What a release's own code (imported from its folder, as its entry's resolved path imports it) says."""
        path = os.path.join(self.home, "probe.py")
        with open(path, "w") as f:
            f.write(PROBE)
        p = subprocess.run([sys.executable, path, bin_], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env=env_for(self.home, SHEPHERDR_ROOT=self.root), timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def setUp(self):
        super().setUp()
        layout.write_marker(self.root, "insiders")
        self.a = self.release("aaaaaaaaaaaa")
        self.b = self.release("bbbbbbbbbbbb", change="the next release")
        self.point("aaaaaaaaaaaa")
        self.live = self.r("current", "mods", "tasks", "bin", "shepherdr-task")

    def test_a_release_names_its_entry_through_current(self):
        a = self.probe(self.a)
        self.assertEqual(a["entry"], os.path.join(os.path.realpath(self.a), "shepherdr-task"), "its own file")
        self.assertEqual(a["live"], self.live, "started and re-exec'd through current, never the release's own path")
        self.assertIsNone(a["follow"], "current names this release: nothing to follow")

    def test_its_reexec_follows_currents_new_target(self):
        """The scheduler started on release a keeps its hash; current switched to b, the code it would start now is
        b's, so its next round re-execs into current, which runs b."""
        a = self.probe(self.a)
        b = self.probe(self.b)
        self.assertNotEqual(a["own"], b["own"])
        self.point("bbbbbbbbbbbb")
        again = self.probe(self.a)     # a's code, still running, after the switch
        self.assertEqual(again["own"], a["own"])
        self.assertEqual(again["follow"], self.live)
        self.assertEqual(os.path.realpath(again["follow"]), os.path.join(os.path.realpath(self.b), "shepherdr-task"))
        self.assertIsNone(self.probe(self.b)["follow"], "on b, current's: it stays")

    def test_through_current_leaves_every_other_path_as_it_is(self):
        stable = self.p(".local", "share", "shepherdr", "mods", "tasks", "bin", "shepherdr-task")
        self.assertEqual(layout.through_current(stable), stable)
        self.assertEqual(layout.through_current(TASK_CLI), TASK_CLI, "a checkout")
        os.remove(self.r("current"))
        mine = os.path.join(self.a, "shepherdr-task")
        self.assertEqual(layout.through_current(mine), mine, "no current yet: the release's own path")

    def ensure(self, live, entry, argv):
        """scheduler.ensure_scheduler with hc faked: (what it returned, the hc calls it made). argv: the running
        scheduler's command line, or None when none runs."""
        from shepherdr_task import scheduler
        calls = []
        k = {"state": "live", "foreground": {"argv": argv}} if argv else None
        with mock.patch.object(scheduler, "hc_json", lambda *a: k), \
                mock.patch.object(scheduler, "run", lambda c: (calls.append(c), types.SimpleNamespace(returncode=0, stderr=""))[1]), \
                mock.patch.object(scheduler, "ENTRY", entry), mock.patch.object(scheduler, "LIVE_ENTRY", live), \
                mock.patch.object(scheduler, "read_list", lambda p: {}), mock.patch.object(scheduler, "store_files", lambda: []):
            out = scheduler.ensure_scheduler(want=True)
        return out, calls

    def test_ensure_starts_a_channels_scheduler_through_current(self):
        own = os.path.join(self.a, "shepherdr-task")
        out, calls = self.ensure(self.live, own, None)
        self.assertTrue(out["started"])
        self.assertEqual(calls[-1][-3:], [sys.executable, self.live, "scheduler"])

    def test_ensure_replaces_a_scheduler_an_older_release_started_by_its_own_path(self):
        """The 2026-12-02 run: the scheduler ran releases/<old>/…/shepherdr-task, so it never moved. The new release's
        ensure (its activation's) replaces it with one through current, with no hand restart."""
        old = os.path.join(self.a, "shepherdr-task")
        out, calls = self.ensure(self.live, os.path.join(self.b, "shepherdr-task"), [sys.executable, old, "scheduler"])
        self.assertEqual([c[:3] for c in calls[:2]], [["hc", "kill", "shepherdr-automations"],
                                                       ["hc", "rm", "shepherdr-automations"]])
        self.assertEqual(calls[2][-3:], [sys.executable, self.live, "scheduler"])
        self.assertEqual((out["running"], out["started"], out.get("restarted")), (True, True, True))
        self.assertIn("current", out["note"])
        # one already through current is left running
        out, calls = self.ensure(self.live, old, [sys.executable, self.live, "scheduler"])
        self.assertEqual((calls, out["running"], out["started"]), ([], True, False))

    def test_stables_start_path_is_unaffected(self):
        """No root: LIVE_ENTRY is ENTRY itself, the scheduler starts and re-execs on it, and a running one is never
        replaced for its path (here one an older install left at another path)."""
        from shepherdr_task import base, scheduler
        self.assertNotIn(layout.ROOT_VAR, os.environ)
        self.assertEqual(base.LIVE_ENTRY, base.ENTRY)
        stable = self.p(".local", "share", "shepherdr", "mods", "tasks", "bin", "shepherdr-task")
        live = layout.through_current(stable)
        out, calls = self.ensure(live, stable, None)
        self.assertEqual(calls[-1][-3:], [sys.executable, stable, "scheduler"])
        out, calls = self.ensure(live, stable, [sys.executable, "/elsewhere/shepherdr-task", "scheduler"])
        self.assertEqual((calls, out["running"], out["started"]), ([], True, False))
        with mock.patch.object(scheduler, "script_hash", lambda path=None: "h"):
            self.assertIsNone(scheduler.follow("h"))


if __name__ == "__main__":
    unittest.main()
