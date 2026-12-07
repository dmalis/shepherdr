"""A task's agent can't take down the session it runs in (SHEP-323, shepherdr_task/guard.py).

SHEP-321's agent ran `export HC_SESSION=shep321try` in one shell call and a bare `hc server stop` in the next; the
export was gone, the terminal's own HC_SESSION=shepherdr was back, and the live core went down with every agent.
These run the guard's stand-ins with fake commands behind them; RealCore (opt-in: SHEPHERDR_REAL_CORE=1 and an hc
on PATH) replays the same two calls inside a real throwaway core standing in for the live one."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import guard  # noqa: E402

REAL_HOME = home_guard.REAL   # the person's real home, never named by a test line

# Every program a test line can reach is one of these recording fakes, never the real one (incident 2026-12-04: task
# 868's Stand took its fakes from guard.GUARDED, which had no rm yet, and put the real /usr/bin:/bin after them, so its
# `rm -rf --no-preserve-root /` line ran the real rm and deleted the person's home). A fixed list, apart from GUARDED.
# A fake records its call and runs nothing, not even the command it is handed (sudo rm, ssh x rm).
FAKES = ("hc", "herdr-core", "systemctl", "launchctl", "pkill", "killall", "kill", "shepherdr", "sudo",
         "su", "doas", "rm", "rmdir", "unlink", "mv", "cp", "ln", "install", "find", "git", "chmod", "chown",
         "dd", "truncate", "shred", "rsync", "tar", "bash", "zsh", "python3", "node", "bun", "perl", "ssh", "curl",
         "claude", "codex", "sleep", "gh", "docker", "podman", "gcloud", "wrangler", "bwrap", "unshare")
# The only real programs on a test line's PATH: the shell the guard and the line run in, wrappers that only run the
# next program by its name on PATH (so the guard is seen through them, and what they reach is a fake), and what the
# guard reads with (ps, grep). Anything else fails loudly (127, not found).
HELPERS = ("sh", "env", "xargs", "timeout", "nice", "nohup", "ps", "grep")
FAKE = """#!/bin/sh
echo "${0##*/} HC_SESSION=${HC_SESSION:-} $*" >> "$FAKE_LOG"
"""


class Stand(unittest.TestCase):
    """A task's terminal on a stand: the guard first on PATH, then the fakes, then only HELPERS. Each test has a
    scratch HOME (so ~ and $HOME are the stand's) with canaries, and a folder standing in for / (self.canary_root). A line may
    not name /, the test's own folder's parents or the real home (through .. or a link too), and every canary must be
    whole when the test ends."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake, self.helpers = os.path.join(self.tmp, "real"), os.path.join(self.tmp, "helpers")
        os.makedirs(self.fake)
        os.makedirs(self.helpers)
        for name in FAKES:
            p = os.path.join(self.fake, name)
            with open(p, "w") as f:
                f.write(FAKE)
            os.chmod(p, 0o755)
        for name in HELPERS:
            real = next((os.path.join(d, name) for d in ("/bin", "/usr/bin") if os.access(os.path.join(d, name), os.X_OK)), None)
            if not real:
                self.fail(f"no {name} in /bin or /usr/bin: the stand needs it")
            self.assertFalse(os.path.exists(os.path.join(self.fake, name)), f"{name} is a helper and a fake")
            os.symlink(real, os.path.join(self.helpers, name))
        self.log = os.path.join(self.tmp, "log")
        self.dir = guard.guard_dir(os.path.join(self.tmp, "store"))
        # the scratch HOME and the folder standing in for /, with canaries in both
        self.canary_home, self.canary_root = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "root")
        self.canaries = {}
        for rel in ("home/.ssh/authorized_keys", "home/.local/bin/shepherdr-task", "home/dev/proj/.git/HEAD",
                    "root/etc/passwd", "root/usr/bin/bun"):
            p = os.path.join(self.tmp, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(f"canary {rel}\n")
            self.canaries[p] = f"canary {rel}\n"
        self.addCleanup(self.assert_canaries)   # runs before the folder is removed

    def assert_canaries(self):
        for p, want in self.canaries.items():
            try:
                with open(p) as f:
                    got = f.read()
            except OSError as e:
                got = f"gone ({e.strerror})"
            self.assertEqual(got, want, f"a canary changed: {p}")

    def safe(self, line):
        """Fail on a test line in 868's shapes: one that names `/`, `--no-preserve-root`, a parent of this test's
        folder, or the real home or a parent of it, by name, through .. or through a link. 868's lines did, and its run
        took the person's home with it. (A path elsewhere, `PATH=/usr/bin` say, is only words to a fake.)"""
        try:
            words = shlex.split(line, posix=True)
        except ValueError:
            words = line.split()
        for w in words:
            if " " in w and w != line:
                self.safe(w)   # a quoted shell body (sh -c '...'): its own words too
            parts = [w]
            if re.match(r"^-*[A-Za-z_][A-Za-z0-9_-]*=", w):
                parts = w.split("=", 1)[1].split(":")
            for x in parts:
                bad = x.startswith("--no-preserve-root")
                if not bad and "/" in x and not x.startswith("$"):
                    p = os.path.realpath(os.path.join(self.tmp, x))

                    def above(g):
                        return g.startswith(p.rstrip(os.sep) + os.sep)

                    ours = p == self.tmp or p.startswith(self.tmp + os.sep)
                    bad = p == "/" or above(self.tmp) or (not ours and (p == REAL_HOME or above(REAL_HOME)
                                                                         or p.startswith(REAL_HOME + os.sep)))
                if bad:
                    self.fail(f"a test line may not name {x!r} ({line}): / and the folders above this test's own "
                              "stay out of test lines; use self.canary_root or self.canary_home")

    def call(self, line, session="shepherdr", start=None, **env):
        """One shell call inside a task's terminal: HC_SESSION from its core, the guard first on PATH, as launch
        starts the agent (guard_argv; start=guard.assistant_argv: an Assistant's), each call a new shell, in the
        test's own folder."""
        self.safe(line)
        e = {"HOME": self.canary_home, "PATH": f"{self.fake}:{self.helpers}", "FAKE_LOG": self.log, "HC_SESSION": session, **env}
        argv = (start or guard.guard_argv)(["sh", "-c", line], session, os.path.join(self.tmp, "store"))
        r = subprocess.run(argv, env=e, cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        if r.returncode == 127 or re.search(r"(^|\n)[^\n]*: (command )?not found", r.stderr):
            self.fail(f"{line!r} reached a program the stand has no fake for (add it to FAKES): {r.stderr.strip()}")
        return r

    def ran(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []


class TheStand(Stand):
    """The stand itself (5.1 of the incident plan): a test line can't reach a real program or the host."""

    def test_every_guarded_name_has_a_fake(self):
        self.assertEqual(set(guard.GUARDED) - set(FAKES), set())

    def test_no_real_program_is_reachable(self):
        r = self.call("for n in rm rmdir mv find git sudo chmod launchctl; do command -v $n; done")
        found = r.stdout.split()
        self.assertEqual(len(found), 8, r.stdout)
        for p in found:   # the guard's stand-in first where it has one, a fake otherwise; never the real program
            self.assertTrue(p.startswith((self.fake + os.sep, self.dir + os.sep)), p)
        r = self.call("for n in ls cat python3 perl; do command -v $n || echo missing; done")
        self.assertEqual(r.stdout.split(), ["missing", "missing", os.path.join(self.fake, "python3"),
                                            os.path.join(self.fake, "perl")])

    def test_a_destructive_line_runs_only_the_fake(self):
        for line in (f"rm -rf {self.canary_root}", f"sh -c 'rm -rf {self.canary_home}'", f"cd {self.canary_home}/dev && rm -rf proj",
                     f"env rm -rf {self.canary_root}", f"sudo rm -rf {self.canary_root}", f"echo {self.canary_root} | xargs rm -rf",
                     f"find {self.canary_root} -delete", f"git -C {self.canary_home}/dev/proj clean -fdx"):
            with self.subTest(line):
                r = self.call(line)
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x.split(" ", 1)[0] for x in self.ran()], ["rm", "rm", "rm", "rm", "sudo", "rm", "find", "git"])
        # assert_canaries (a cleanup) finds every canary whole

    def test_a_quoted_shell_body_is_read_too(self):
        """Codex 1 and 2, Spec 6 and 7: `sh -c '...'` is read word by word as well."""
        with self.assertRaises(self.failureException):
            self.call("sh -c 'rm -rf /'")
        self.assertEqual(self.ran(), [])

    def test_a_missing_program_fails_even_when_a_later_one_succeeds(self):
        with self.assertRaises(self.failureException):
            self.call("no-such-program-here; true")

    def test_lines_in_868s_shapes_are_refused_before_they_run(self):
        link, home_link = os.path.join(self.tmp, "root-link"), os.path.join(self.tmp, "home-link")
        os.symlink("/", link)
        os.symlink(REAL_HOME, home_link)
        for line in ("rm -rf /", "rm -rf --no-preserve-root x", f"rm -rf {link}/", f"rm -rf {home_link}",
                     "rm -Rf ../../", f"rm -fr {os.path.dirname(self.tmp)}", f"rm -rf {self.tmp}/..",
                     f"rm -rf {REAL_HOME}", f"rm -rf {REAL_HOME}/.ssh", f"rm -rf {os.path.dirname(REAL_HOME)}",
                     f"rm -rf --dir={link}"):
            with self.subTest(line):
                with self.assertRaises(AssertionError):
                    self.call(line)
        self.assertEqual(self.ran(), [])

    def test_a_program_with_no_fake_fails_loudly(self):
        with self.assertRaises(AssertionError) as e:
            self.call("ls")
        self.assertIn("no fake", str(e.exception))

    def test_a_changed_canary_fails_the_test(self):
        p = next(iter(self.canaries))
        with open(p, "w") as f:
            f.write("changed")
        with self.assertRaises(AssertionError):
            self.assert_canaries()
        with open(p, "w") as f:
            f.write(self.canaries[p])


class BoundaryAgain(Stand):
    """Stage 1 (docs/boundary.md, option A): inside the execution boundary, `hc run … -- cmd` starts cmd through the
    boundary's runner again, since herdr-core starts it outside the sandbox. A slip is caught; an agent set on leaving
    is not (hc by its full path): stage 2 is the real wall."""

    def setUp(self):
        super().setUp()
        self.again = os.path.join(self.tmp, "again.sh")
        with open(self.again, "w") as f:
            f.write("#!/bin/sh\nexec \"$@\"\n")
        os.chmod(self.again, 0o755)

    def after_dashes(self):
        [line] = self.ran()
        words = line.split(" -- ", 1)[1].split()
        return [("GUARD" if w.endswith("/shepherdr-guard") else w) for w in words]

    def test_a_local_run_starts_through_the_runner(self):
        """... and with the guard first on its PATH, labelled or not (Codex 3), so its own next hc run is seen too."""
        r = self.call("hc run --bg --name x -- echo hi", session="throwaway", SHEPHERDR_BOUNDARY_AGAIN=self.again)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.after_dashes(), [self.again, "GUARD", "throwaway", "echo", "hi"])

    def test_one_already_through_it_is_not_wrapped_twice(self):
        self.call(f"hc run --bg -- {self.again} codex review", session="throwaway", SHEPHERDR_BOUNDARY_AGAIN=self.again)
        self.assertEqual(self.after_dashes(), [self.again, "GUARD", "throwaway", "codex", "review"])

    def test_a_reviewers_view_is_its_own_runner(self):
        """#1083: a worker starts its reviewer through its read-only view (launch.view_of): that view goes first, in
        the worker's script's place, so it never runs inside the worker's own writable wall. From a view, another
        script beside it (the worker's own, say) is never taken: it is wrapped by the view like any command."""
        worker = os.path.join(self.tmp, "7fb70c99.again")
        views = [os.path.join(self.tmp, f"7fb70c99.view-{who}.again") for who in ("codex", "claude", "any")]
        for view in views:
            if os.path.exists(self.log):
                os.unlink(self.log)
            self.call(f"hc run --bg -- {view} codex review", session="throwaway", SHEPHERDR_BOUNDARY_AGAIN=worker)
            self.assertEqual(self.after_dashes(), [view, "GUARD", "throwaway", "codex", "review"])
        # any other command still goes through the worker's own
        os.unlink(self.log)
        self.call("hc run --bg -- codex review", session="throwaway", SHEPHERDR_BOUNDARY_AGAIN=worker)
        self.assertEqual(self.after_dashes(), [worker, "GUARD", "throwaway", "codex", "review"])
        # a view's own next hop keeps its view: the worker's writable script, or another view, is never its runner
        for other in (worker, views[2]):
            os.unlink(self.log)
            self.call(f"hc run --bg -- {other} sh", session="throwaway", SHEPHERDR_BOUNDARY_AGAIN=views[0])
            self.assertEqual(self.after_dashes(), [views[0], "GUARD", "throwaway", other, "sh"])
        # a name that only looks like a view (a path out of its folder) is no view
        os.unlink(self.log)
        odd = os.path.join(self.tmp, "7fb70c99.view-x/../../evil.again")
        self.call(f"hc run --bg -- {odd} sh", session="throwaway", SHEPHERDR_BOUNDARY_AGAIN=worker)
        self.assertEqual(self.after_dashes()[0], worker)

    def test_the_guard_puts_the_marks_back_into_an_env_i_command(self):
        """Codex 4: a helper's command that starts `env -i ...` keeps the boundary's marks, so its own next hc run is
        wrapped too."""
        self.call("true", session="throwaway")
        guard_bin = os.path.join(self.dir, "shepherdr-guard")
        env = {"HOME": self.canary_home, "PATH": f"{self.fake}:{self.helpers}", "SHEPHERDR_BOUNDARY_AGAIN": self.again,
               "SHEPHERDR_BOUNDARY": "bwrap"}
        r = subprocess.run([guard_bin, "throwaway", "env", "-i", "sh", "-c",
                            'echo "$SHEPHERDR_BOUNDARY_AGAIN|$SHEPHERDR_BOUNDARY|$SHEPHERDR_GUARD_SESSION"'],
                           env=env, cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.stdout.strip(), f"{self.again}|bwrap|throwaway", r.stderr)
        # Codex 5: and with no PATH of its own, the guard's first, so its bare `hc run` is the guard's again
        r = subprocess.run([guard_bin, "throwaway", "env", "-i", "sh", "-c", "command -v hc"], env=env, cwd=self.tmp,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.stdout.strip(), os.path.join(self.dir, "hc"), r.stderr)
        # Codex 6: and what it starts reaches the install's own hc (here the recording one), through the runner
        r = subprocess.run([guard_bin, "throwaway", "env", "-i", f"FAKE_LOG={self.log}", "sh", "-c",
                            "hc run --bg -- echo hi"], env=env,
                           cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.after_dashes()[:2], [self.again, "GUARD"])
        # Codex 7: herdr-core's own bare PATH, the install's hc only in ~/.local/bin: it is still found behind the guard
        os.unlink(self.log)
        local = os.path.join(self.canary_home, ".local", "bin")
        os.makedirs(local, exist_ok=True)
        shutil.copy(os.path.join(self.fake, "hc"), os.path.join(local, "hc"))
        bare = {**env, "PATH": self.helpers}
        r = subprocess.run([guard_bin, "throwaway", "env", "-i", f"FAKE_LOG={self.log}", f"HOME={self.canary_home}",
                            "sh", "-c", "hc run --bg -- echo hi"], env=bare, cwd=self.tmp, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.after_dashes()[:2], [self.again, "GUARD"])

    def test_a_run_without_its_dashes_is_refused(self):
        r = self.call("hc run echo hi", session="throwaway", SHEPHERDR_BOUNDARY_AGAIN=self.again)
        self.assertEqual(r.returncode, 77)
        self.assertIn("needs `--`", r.stderr)
        self.assertEqual(self.ran(), [])

    def test_outside_the_boundary_nothing_changes(self):
        self.call("hc run --bg -- echo hi", session="throwaway")
        self.assertEqual(self.ran(), ["hc HC_SESSION=throwaway run --bg -- echo hi"])


class Unreachable(Stand):
    """#1175: inside a task's sandbox, a program that needs what the wall keeps out runs as asked and, when it fails,
    says what the wall keeps out and to ask the Assistant once (boundary.UNREACHABLE); outside, and when it works, it
    says nothing more."""

    def setUp(self):
        super().setUp()
        # the stand's fakes are what is installed: guard_argv writes the guard folder from this process's PATH
        p = mock.patch.dict(os.environ, {"PATH": f"{self.fake}:{self.helpers}"})
        p.start()
        self.addCleanup(p.stop)
        self.dir = guard.guard_dir(os.path.join(self.tmp, "store"))

    def failing(self, name, rc=1):
        with open(os.path.join(self.fake, name), "w") as f:
            f.write(FAKE + f"echo '{name}: it failed' >&2\nexit {rc}\n")

    def test_every_program_the_wall_keeps_out_has_a_fake_and_a_stand_in(self):
        from shepherdr_task import boundary
        self.assertEqual(set(boundary.UNREACHABLE) - set(FAKES), set())   # each installed here: the stand's fakes
        for name in boundary.UNREACHABLE:
            self.assertEqual(os.readlink(os.path.join(self.dir, name)), "guard.sh")

    def test_inside_the_wall_a_failure_says_what_the_wall_keeps_out(self):
        for name, said in (("docker", "Docker's socket may be out of reach inside this task's sandbox"),
                           ("gcloud", "gcloud writes its config, logs and token cache in the home folder, which is read-only"),
                           ("wrangler", "wrangler writes its config"),
                           ("bwrap", "bwrap may be unable to start a sandbox inside this task's sandbox"),
                           ("unshare", "where the kernel restricts unprivileged user namespaces")):
            self.failing(name, 3)
            r = self.call(f"{name} run --x", session="throwaway", SHEPHERDR_BOUNDARY="bwrap")
            self.assertEqual(r.returncode, 3, r.stderr)
            self.assertIn(f"{name}: it failed", r.stderr)   # its own words first
            self.assertIn(said, r.stderr)
            self.assertIn("ask your Assistant to run it outside the sandbox", r.stderr)
            self.assertNotIn("chown", r.stderr)
        self.assertEqual([x.split(" HC_SESSION")[0] for x in self.ran()], ["docker", "gcloud", "wrangler", "bwrap", "unshare"])

    def test_a_program_that_isnt_installed_gets_no_stand_in(self):
        """Review round 1: `command -v bwrap` (a repo's check choosing its path) finds nothing where nothing is
        installed, and a stand-in left from when it was goes."""
        os.remove(os.path.join(self.fake, "bwrap"))
        d = guard.guard_dir(os.path.join(self.tmp, "store"), path=self.fake)
        self.assertFalse(os.path.lexists(os.path.join(d, "bwrap")))
        self.assertTrue(os.path.lexists(os.path.join(d, "docker")))
        r = subprocess.run(["sh", "-c", "command -v bwrap"], env={"PATH": f"{d}:{self.fake}:{self.helpers}",
                                                                   "HOME": self.canary_home},
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_when_it_works_or_outside_the_wall_nothing_more_is_said(self):
        r = self.call("docker ps", session="throwaway", SHEPHERDR_BOUNDARY="bwrap")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.failing("docker")
        r = self.call("docker ps", session="throwaway")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(), "docker: it failed")


class Refuses(Stand):
    def test_shep321_bare_stop_after_an_export_in_an_earlier_call(self):
        r1 = self.call("export HC_SESSION=shep321try; unset HC_TERMINAL_SOCKET; hc run --bg --name p1 -- sleep 30")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r2 = self.call("hc server stop")
        self.assertEqual(r2.returncode, 77)
        self.assertIn('stop the live session "shepherdr"', r2.stderr)
        self.assertIn("HC_SESSION=<throwaway> hc server stop", r2.stderr)
        self.assertEqual(self.ran(), ["hc HC_SESSION=shep321try run --bg --name p1 -- sleep 30"])

    def test_a_throwaway_session_named_on_the_command_goes_through(self):
        self.assertEqual(self.call("HC_SESSION=shep321try hc server stop").returncode, 0)
        self.assertEqual(self.call("HC_SESSION=shep321try hc server restart").returncode, 0)
        self.assertEqual(self.ran(), ["hc HC_SESSION=shep321try server stop", "hc HC_SESSION=shep321try server restart"])

    def test_protected_sessions(self):
        for line in ("hc server restart", "hc --json server stop", "herdr-core server stop",
                     "HC_SESSION=shepherdr hc server stop", "HC_SESSION=default hc server stop",
                     "unset HC_SESSION; hc server stop", "HC_SESSION=mine hc server stop", "hc update",
                     "hc update --version 0.2.0", "HC_SESSION=x hc update"):
            with self.subTest(line):
                self.assertEqual(self.call(line, session="mine").returncode, 77)
        self.assertEqual(self.ran(), [])

    def test_everyday_hc_goes_through(self):
        for line in ("hc ls", "hc run --bg --name x -- claude", "hc wait x --timeout 600", "hc kill x", "hc server status",
                     "hc server --help", "hc update --help", "hc read x --lines 400"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0, line)
        self.assertEqual(len(self.ran()), 8)

    def test_services_and_processes(self):
        refused = ("systemctl --user stop hc-serve-02a62dc5.service", "systemctl --user restart shepherdr.service",
                   "systemctl --user kill hc-hold-9a76bbbf.service", "pkill -f herdr-core", "pkill hc",
                   "killall herdr-core", "pkill -f 'bun service/main.ts'")
        for line in refused:
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 77)
        self.assertEqual(self.ran(), [])
        for line in ("systemctl --user status shepherdr.service", "systemctl --user list-units", "pkill -f 'vite preview'",
                     "systemctl --user stop my-own.service"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0)

    def test_installer_on_the_live_home(self):
        for line in ("shepherdr update", "shepherdr install --yes", "shepherdr uninstall", "shepherdr migrate --rollback",
                     "shepherdr web serve-from vm", "shepherdr secrets move-to vm"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 77)
        for line in ("shepherdr install --root /tmp/x", "shepherdr update --dry-run", "shepherdr doctor", "shepherdr version",
                     "shepherdr web status", "shepherdr where"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0)

    def test_212_no_keys_in_its_own_reviewers_screen(self):
        """dmalis/shepherdr#212: a worker answered its reviewer's folder-trust screen with keys; that's the person's.
        Known by the terminal's role label (the real hc's `get`), whichever address names it."""
        with open(os.path.join(self.fake, "hc"), "w") as f:
            f.write(FAKE + 'if [ "$1" = get ]; then case "$2" in\n'
                    '  sd-4-review|t5) echo \'{"address":"t5","labels":{"shepherdr.role":"reviewer","shepherdr.task":"x#4"}}\' ;;\n'
                    '  demo-1-helper) echo \'{"address":"t6","labels":{"shepherdr.role": "helper"}}\' ;;\n'
                    '  visual-review|t9) echo \'{"address":"t9","labels":{"shepherdr.task":"x#4"}}\' ;;\n'
                    '  *) exit 1 ;;\nesac; fi\n')
        for line in ("hc keys sd-4-review down enter", "hc keys t5 enter", "hc keys demo-1-helper --text y",
                     "HC_SESSION=shepherdr hc keys sd-4-review enter"):
            with self.subTest(line):
                r = self.call(line)
                self.assertEqual(r.returncode, 77)
                self.assertIn("the person's to answer", r.stderr)
        self.assertFalse([x for x in self.ran() if " keys " in x])
        # its own test terminals (whatever their names), a throwaway session's reviewer, and waiting on or reading
        # its reviewer go through
        for line in ("hc keys t9 enter", "hc keys visual-review down", "hc keys gone-review enter",
                     "HC_SESSION=try212 hc keys sd-4-review enter", "hc wait sd-4-review --timeout 600",
                     "hc read sd-4-review --lines 400", "hc kill t5"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0, line)
        self.assertEqual(len([x for x in self.ran() if " get " not in x]), 7)

    def test_never_into_an_agents_own_menu(self):
        """never-stalls 4a (review round 1): the Assistant's nudge or a worker's message (`hc send`) or keys into an
        agent on its own menu (Codex's rate-limit switch) would answer it with its Enter: refused, even marked as the
        person's ask. shepherdr-task (this checkout's, on PATH) reads the screen; words about the menu are no menu."""
        with open(os.path.join(ROOT, "test", "agent-menu-screens.json")) as f:
            shots = json.load(f)["screens"]
        on = next(s for s in shots if s["menu"] == "rate-limit")["text"]
        quoted = next(s for s in shots if s["menu"] is None)["text"]
        # review round 3: an ordinary draft that looks like it (Yes, set … / No, keep …), wide and at 20 columns, holds nothing
        drafts = [s["text"] for s in shots if s["menu"] is None and re.search(r"ordinary draft|same draft", s["why"])]
        self.assertEqual(len(drafts), 4)  # and #925's last review: a reply above it quoting the screen
        # #925: Claude Code's Auto mode opt-in, at every width the fixture has (down to 20 columns, where every phrase wraps)
        autos = [s["text"] for s in shots if s["menu"] == "auto-mode"]
        self.assertGreater(len(autos), 5)
        # layer 6c, review round 1: a pane 8 or 5 rows tall on the 20-column screen, No selected, its heading and first
        # choice scrolled off: herdr-core's read gives its visible rows, and `--lines N` of history above them
        tall = next(s["text"] for s in shots if "20 columns, No selected" in s["why"])

        def rows(n):
            return (f"  short-{n}|ts{n}) if [ \"$4\" = 0 ]; then printf '%s\\n' '{json.dumps({'text': chr(10).join(tall[-n:])})}'; "
                    f"else printf '%s\\n' '{json.dumps({'text': chr(10).join(tall)})}'; fi ;;\n")
        with open(os.path.join(self.fake, "hc"), "w") as f:
            f.write(FAKE + 'if [ "$1" = read ]; then case "$2" in\n'
                    f"  shop-1-review|t5) printf '%s\\n' '{json.dumps({'text': chr(10).join(on)})}' ;;\n"
                    + "".join(f"  auto-{i}|ta{i}) printf '%s\\n' '{json.dumps({'text': chr(10).join(text)})}' ;;\n" for i, text in enumerate(autos))
                    + "".join(f"  draft-{i}|td{i}) printf '%s\\n' '{json.dumps({'text': chr(10).join(text)})}' ;;\n" for i, text in enumerate(drafts))
                    + f"  shop-2|t6) printf '%s\\n' '{json.dumps({'text': chr(10).join(quoted)})}' ;;\n"
                    + rows(8) + rows(5)
                    + '  *) exit 1 ;;\nesac; fi\n')
        # shepherdr-task's `_on-menu` (it refuses hc under this test's HOME): its own read (helper_wait.menu_shown, the
        # history it asks for) over this fake hc, and its exit codes
        with open(os.path.join(self.fake, "shepherdr-task"), "w") as f:
            f.write('#!/bin/sh\n[ "$1" = _on-menu ] || exit 2\n'
                    f'PYTHONPATH="{os.path.join(ROOT, "mods", "tasks", "bin")}" "{sys.executable}" -c \'import subprocess, sys\n'
                    'from shepherdr_task import helper_wait\n'
                    'helper_wait.run = lambda argv, timeout=None: subprocess.run(argv, capture_output=True, text=True, timeout=timeout)\n'
                    'm = helper_wait.menu_shown(sys.argv[1])\n'
                    "sys.exit(3 if m is False else 0 if m else 1)' \"$2\"\n")
        os.chmod(os.path.join(self.fake, "shepherdr-task"), 0o755)
        for line in ("hc send shop-1-review 'how is it going?'", "hc send t5 hi", "hc keys shop-1-review down enter",
                     "SHEPHERDR_GUARD_ASKED=1 hc send t5 'Keep current model'",
                     *(line for i in range(len(autos)) for line in (f"hc send auto-{i} 'how is it going?'", f"hc keys ta{i} enter")),
                     *(line for n in (8, 5) for line in (f"hc send short-{n} 'how is it going?'", f"hc keys ts{n} enter"))):
            with self.subTest(line):
                r = self.call(line, start=guard.assistant_argv)
                self.assertEqual(r.returncode, 77, r.stderr)
                self.assertIn("the person's to answer in its terminal", r.stderr)
        self.assertFalse([x for x in self.ran() if " send " in x or " keys " in x])
        # words about it, another session's agent, an unreadable screen, another machine: they go as before
        for line in (*(line for i in range(len(drafts)) for line in (f"hc send draft-{i} hi", f"hc keys td{i} enter")),
                     "hc send shop-2 hi", "hc send t6 hi", "HC_SESSION=try4a hc send t5 hi", "hc send gone-1 hi",
                     "hc send t5 --on vm hi", "hc read t5 --lines 400"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0, line)
        self.assertEqual(len([x for x in self.ran() if " send " in x]), 5 + len(drafts))

    def test_584_its_refusals_name_the_one_wait(self):
        """dmalis/shepherdr#584: both refusals that say to wait name the briefs' wait on a reviewer or helper (#562:
        wait-for, 90 s, again on each exit 3), never `hc wait … --timeout 600`; a send to another agent on its menu
        names no wait-for, nor does either to a caller that may not wait on it (review round 1: another task's reviewer:
        wait-for refused the very command the refusal named). shepherdr-task's `_may-wait` (wait-for's own checks) says."""
        from shepherdr_task.wait_words import wait_line
        with open(os.path.join(self.fake, "hc"), "w") as f:
            f.write(FAKE + 'if [ "$1" = get ]; then case "$2" in\n'
                    '  sd-4-review|t5|other-9-review|t8) echo \'{"address":"t5","labels":{"shepherdr.role":"reviewer"}}\' ;;\n'
                    '  t7) echo \'{"address":"t7","labels":{"shepherdr.task":"x#4"}}\' ;;\n'
                    '  *) exit 1 ;;\nesac; fi\n')
        # t5, t7 and t8 show their own menu; the caller may wait on sd-4-review and t5 only
        with open(os.path.join(self.fake, "shepherdr-task"), "w") as f:
            f.write('#!/bin/sh\ncase "$1 $2" in\n  "_on-menu t5"|"_on-menu t7"|"_on-menu t8") exit 0 ;;\n'
                    '  "_may-wait sd-4-review"|"_may-wait t5") exit 0 ;;\nesac\nexit 1\n')
        os.chmod(os.path.join(self.fake, "shepherdr-task"), 0o755)
        for line, name in (("hc keys sd-4-review enter", "sd-4-review"), ("hc send t5 hi", "t5")):
            with self.subTest(line):
                r = self.call(line)
                self.assertEqual(r.returncode, 77, r.stderr)
                self.assertIn(f"({wait_line(name)}).", r.stderr)
                self.assertIn("in the foreground, again on each exit 3 until it says done", r.stderr)
                self.assertNotIn("--timeout 600", r.stderr)
                self.assertNotIn("hc wait", r.stderr)
        for line, end in (("hc send t7 hi", "Leave it until they have answered it."),
                          ("hc send t8 hi", "Leave it until they have answered it."),
                          ("hc keys other-9-review enter", "then leave it to them.")):
            with self.subTest(line):
                r = self.call(line)
                self.assertEqual(r.returncode, 77, r.stderr)
                self.assertIn(end, r.stderr)
                self.assertNotIn("wait-for", r.stderr)
                self.assertNotIn("hc wait", r.stderr)

    def on_menu_fake(self):
        """shepherdr-task's `_on-menu` stand-in: t5 shows its own menu, nothing else does; each terminal asked is logged."""
        self.asked = os.path.join(self.tmp, "asked")
        with open(os.path.join(self.fake, "shepherdr-task"), "w") as f:
            f.write(f'#!/bin/sh\n[ "$1" = _on-menu ] || exit 2\necho "$2" >> "{self.asked}"\n[ "$2" = t5 ]\n')
        os.chmod(os.path.join(self.fake, "shepherdr-task"), 0o755)

    def test_495_every_send_form_checks_the_terminal_it_types_into(self):
        """dmalis/shepherdr#495's review: the guard took the first word after `send` as the terminal, so `hc send --if
        idle t5 msg` checked "idle", and `hc send t5 help` (a "help" word anywhere) skipped the check: both reached the
        core while a plain send was refused. Now hc send's own options and their values are skipped in every order and
        place, `--` ends them, and a help word is no way through."""
        import itertools
        self.on_menu_fake()
        flags = (["--if", "idle"], ["--timeout", "5"], ["--force"], ["--wait"], ["--json"])
        lines = []
        for k in range(1, len(flags) + 1):
            for combo in itertools.permutations(flags, k):
                words = [w for f in combo for w in f]
                lines.append(["send", *words, "t5", "msg"])   # every order, all before the terminal
        for f in (*flags, ["--if=working"], ["--timeout=9"], ["--json", "--wait"]):
            # each one between the terminal and the text, after the text, and before a `--`
            lines += [["send", "t5", *f, "msg"], ["send", "t5", "msg", *f], ["send", *f, "--", "t5", "msg"]]
        lines += [["send", "t5", "help"], ["send", "t5", "--help"], ["send", "-h", "t5", "msg"], ["send", "--", "t5", "msg"],
                  ["--json", "send", "t5", "msg"], ["send", "t5", "--", "--help"],
                  # an option hc doesn't know (one that may take a value): the word after it is checked too
                  ["send", "--soon", "x", "t5", "msg"], ["send", "--soon", "t5", "msg"],
                  ["keys", "t5", "down", "enter"], ["keys", "--json", "t5", "1"], ["keys", "--", "t5", "enter"],
                  ["keys", "t5", "--help"], ["keys", "-h", "t5", "enter"]]
        for words in lines:
            line = "hc " + " ".join(words)
            with self.subTest(line):
                r = self.call(line)
                self.assertEqual(r.returncode, 77, r.stderr)
                self.assertIn(" t5` would answer the agent's own menu", r.stderr)
        self.assertFalse([x for x in self.ran() if " send" in x or " keys" in x])
        # the same forms to an agent with no menu open go through, each checked once on its own terminal
        os.remove(self.asked)
        for words in lines[:40] + lines[-13:-2]:
            line = "hc " + " ".join(words).replace("t5", "t6")
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0, line)
        with open(self.asked) as f:
            self.assertEqual(set(f.read().split()) - {"x", "msg"}, {"t6"})
        # `hc help send` is hc's help; a help line asks no screen
        os.remove(self.asked)
        for line in ("hc help send t5 msg", "hc send --help", "hc --help"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0, line)
        self.assertFalse(os.path.exists(self.asked))

    def test_495_a_help_word_no_longer_skips_the_other_checks(self):
        # a "help" anywhere let everything through; now only -h/--help (hc prints its help) or `hc help …` does
        self.on_menu_fake()
        r = self.call("hc run --bg --name help --label shepherdr.role=reviewer -- codex review")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("shepherdr-guard", self.ran()[-1], "a reviewer named help is still started guarded")
        self.assertEqual(self.call("hc server stop help").returncode, 77)

    def test_nested_guard_and_rc_files_putting_the_real_one_first_again(self):
        # a second launch inside the first (or an rc file prepending the real folder) still finds the real one
        r = self.call(f'PATH="{self.dir}:{self.dir}:$PATH" hc ls')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ran(), ["hc HC_SESSION=shepherdr ls"])


class HandMerge(Stand):
    """dmalis/shepherdr#889: an Assistant merged four pull requests by hand (`gh pr merge <n> --squash`) and GitHub named
    the account's personal email as each merge's author, public on main. The stand-in gh adds the no-reply address
    Shepherdr's own merges name (merge_guard.no_reply), or refuses the merge; every other gh call goes as typed."""

    MINE, ACCOUNT = "1+dev@users.noreply.github.com", "7+dev@users.noreply.github.com"

    def setUp(self):
        super().setUp()
        # the repo's git email ($FAKE_GIT_EMAIL) and the account's no-reply one from `gh api user` ($FAKE_GH_USER; none:
        # GitHub can't be reached)
        self.fake_of("git", 'if [ "${3:-} ${4:-}" = "config user.email" ]; then echo "${FAKE_GIT_EMAIL:-}"; fi\n')
        self.fake_of("gh", 'if [ "$1 $2" = "api user" ]; then [ -n "${FAKE_GH_USER:-}" ] || { echo "HTTP 502" >&2; exit 1; }\n'
                           '  echo "$FAKE_GH_USER"; fi\n')
        # the real shepherdr-task (its _merge-author, the one rule), with what it runs (git, gh) the stand's fakes
        self.fake_of("shepherdr-task", f'exec "{sys.executable}" "{os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")}" "$@"\n')

    def fake_of(self, name, body):
        p = os.path.join(self.fake, name)
        with open(p, "w") as f:
            f.write(FAKE + body)
        os.chmod(p, 0o755)

    def merges(self):
        return [x.split(" ", 2)[2] for x in self.ran() if x.startswith("gh ") and " pr merge" in x]

    def test_a_merge_by_hand_names_the_repo_s_own_no_reply_email(self):
        for start in (guard.guard_argv, guard.assistant_argv):
            with self.subTest(start.__name__):
                os.path.exists(self.log) and os.remove(self.log)
                r = self.call("gh pr merge 1086 --squash", start=start, FAKE_GIT_EMAIL=self.MINE)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.merges(), [f"pr merge --author-email {self.MINE} 1086 --squash"])
                self.assertIn("shepherdr-task HC_SESSION=shepherdr _merge-author", self.ran())
                self.assertFalse([x for x in self.ran() if x.startswith("gh ") and "api user" in x])

    def test_else_the_account_s_own_no_reply_address(self):
        r = self.call("gh pr merge 1088 --squash -R dmalis/shepherdr", FAKE_GIT_EMAIL="someone@example.com",
                      FAKE_GH_USER=self.ACCOUNT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.merges(), [f"pr merge --author-email {self.ACCOUNT} 1088 --squash -R dmalis/shepherdr"])

    def test_with_neither_the_merge_is_refused_saying_why(self):
        r = self.call("gh pr merge 1090 --squash", FAKE_GIT_EMAIL="someone@example.com")
        self.assertEqual(r.returncode, 77)
        self.assertIn("Shepherdr refused: `gh pr merge` without --author-email", r.stderr)
        self.assertIn("Couldn't reach a GitHub no-reply address to name as the merge's author (HTTP 502)", r.stderr)
        self.assertNotIn("someone@example.com", r.stderr)
        self.assertEqual(self.merges(), [])

    def test_no_shepherdr_task_refuses_too(self):
        os.remove(os.path.join(self.fake, "shepherdr-task"))
        r = self.call("gh pr merge 1092 --squash", FAKE_GIT_EMAIL=self.MINE)
        self.assertEqual(r.returncode, 77)
        self.assertIn("shepherdr-task couldn't be asked for a GitHub no-reply address", r.stderr)
        self.assertEqual(self.merges(), [])

    def test_every_other_gh_call_goes_as_typed_without_asking(self):
        lines = ("gh pr merge 5 --squash --author-email x@example.com", "gh pr merge 5 -A x@example.com",
                 "gh pr merge 5 -Ax@example.com", "gh pr merge 5 --author-email=x@example.com", "gh pr merge --help",
                 "gh pr merge 5 --disable-auto", "gh pr view 5 --json state", "gh issue create -t merge -b x",
                 "gh api -X PUT repos/o/r/pulls/5/merge", "gh pr list --search 'pr merge'")
        for line in lines:
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0, line)
        self.assertEqual([x.split(" ", 2)[2] for x in self.ran()], [" ".join(shlex.split(x)[1:]) for x in lines])


class TwoGuards(Stand):
    """dmalis/shepherdr#324: a scratch store's guard folder put first on PATH inside a task's terminal (whose own guard
    is next): each took the other's stand-in for the real hc, and every hc call handed itself back and forth forever."""

    def test_a_guard_skips_every_guard_folder(self):
        other = guard.guard_dir(os.path.join(self.tmp, "scratch-store"))
        for line in (f'PATH="{other}:$PATH" hc ls', f'PATH="{other}:$PATH" HC_SESSION=x hc server stop',
                     f'PATH="{other}:{self.dir}:$PATH" systemctl --user status x'):
            with self.subTest(line):
                r = subprocess.run(guard.guard_argv(["sh", "-c", line], "shepherdr", os.path.join(self.tmp, "store")),
                                   env={"HOME": os.environ["HOME"], "PATH": f"{self.fake}:/usr/bin:/bin", "FAKE_LOG": self.log,
                                        "HC_SESSION": "shepherdr"}, capture_output=True, text=True, timeout=20)
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ran(), ["hc HC_SESSION=shepherdr ls", "hc HC_SESSION=x server stop",
                                      "systemctl HC_SESSION=shepherdr --user status x"])
        # and both still refuse what they refuse
        r = self.call(f'PATH="{other}:$PATH" hc server stop')
        self.assertEqual(r.returncode, 77)


class IntentSwitch(Stand):
    """Layer 11 (docs/specs/layers/11-guards-and-prompts.md): the stand-in asks the one decision (guard_intent.py,
    through this checkout's `shepherdr-task _guard`) only with the switch guard-intent on, and only for a call whose
    words could match a rule. Off, nothing changes; an answer it can't use leaves the sh rules to decide."""

    def switch(self, on):
        path = os.path.join(self.tmp, "settings.json")
        with open(path, "w") as f:
            json.dump({"everywhere": {"plugins_on": ["guard-intent"] if on else []}}, f)
        p = mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path})
        p.start()
        self.addCleanup(p.stop)

    def task_cli(self, body=None):
        """shepherdr-task on the agent's PATH: this checkout's (body None), or a stand-in with this sh body; each call
        logged."""
        self.asked = os.path.join(self.tmp, "asked")
        run = body or f'exec "{sys.executable}" "{os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")}" "$@"'
        with open(os.path.join(self.fake, "shepherdr-task"), "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> "{self.asked}"\n{run}\n')
        os.chmod(os.path.join(self.fake, "shepherdr-task"), 0o755)

    def asks(self):
        try:
            with open(self.asked) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def test_off_nothing_asks_it(self):
        self.switch(False)
        self.task_cli()
        self.assertEqual(self.call("hc --on vm server stop").returncode, 0)   # the sh rules let this one through
        self.assertEqual(self.call("SHEPHERDR_GUARD_ASKED=1 hc server restart", start=guard.assistant_argv).returncode, 0)
        self.assertEqual(self.asks(), [])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "intent")))

    def test_on_the_decision_stops_what_it_holds(self):
        self.switch(True)
        self.task_cli()
        r = self.call("hc --on vm server stop")
        self.assertEqual(r.returncode, 77, r.stderr)
        self.assertIn('would stop the live session "shepherdr"', r.stderr)
        r = self.call("SHEPHERDR_GUARD_ASKED=1 hc server restart", start=guard.assistant_argv)
        self.assertEqual(r.returncode, 77, r.stderr)
        self.assertIn("Shepherdr held:", r.stderr)
        self.assertIn("from their own terminal", r.stderr)
        self.assertEqual(self.ran(), [])
        # a throwaway session goes through, past both
        self.assertEqual(self.call("HC_SESSION=try11 hc server stop").returncode, 0)
        self.assertEqual(self.ran(), ["hc HC_SESSION=try11 server stop"])

    def test_on_a_prompt_on_any_agents_screen_is_held(self):
        """A worker's trust screen (layer 6's recorded case), read through hc get and hc read as the stand-in's own
        shepherdr-task does: a send or keys into it is held for the developer, from a task or an Assistant."""
        with open(os.path.join(ROOT, "test", "agent-state-cases.json")) as f:
            case = next(c for c in json.load(f)["cases"] if c.get("asks") == "trust")
        screen = case.get("screen")
        screen = "\n".join(screen) if isinstance(screen, list) else (screen or "")
        with open(os.path.join(self.fake, "hc"), "w") as f:
            f.write(FAKE + 'case "$1 $2" in\n'
                    f"  'get t5') printf '%s\\n' '{json.dumps(case['record'])}' ;;\n"
                    f"  'read t5') printf '%s\\n' '{json.dumps({'text': screen})}' ;;\n"
                    "  'get '*|'read '*) exit 1 ;;\nesac\n")
        self.switch(True)
        self.task_cli()
        # shepherdr-task runs hc only on the real home, or a throwaway session with a runtime folder of its own
        run = os.path.join(self.tmp, "run")
        os.makedirs(run, mode=0o700)
        own = {"SHEPHERDR_TASK_THROWAWAY": "1", "SHEPHERDR_SESSION": "try11", "XDG_RUNTIME_DIR": run}
        for line, start in (("hc send t5 'go on'", None), ("hc keys t5 enter", guard.assistant_argv)):
            with self.subTest(line):
                r = self.call(line, session="try11", start=start, **own)
                self.assertEqual(r.returncode, 77, r.stderr)
                self.assertIn("a trust prompt on that agent's screen", r.stderr)
                self.assertIn("only the developer answers, in that agent's own terminal", r.stderr)
        self.assertFalse([x for x in self.ran() if " send " in x or " keys " in x])
        self.assertEqual(self.call("hc send t6 hi", session="try11", **own).returncode, 0)

    def test_on_a_run_that_read_nothing_still_meets_the_menu_check(self):
        """Review round 1: the decision says run when it can't read the terminal's record; the stand-in's own menu read
        (`_on-menu`) still runs after it, so a send can't reach a menu the old guard protected."""
        self.switch(True)
        self.task_cli('case "$1 $2" in "_guard hc") exit 0 ;; "_on-menu t5") exit 0 ;; esac; exit 1')
        r = self.call("hc send t5 hi")
        self.assertEqual(r.returncode, 77, r.stderr)
        self.assertIn("would answer the agent's own menu", r.stderr)
        self.assertEqual(self.asks()[:2], ["_guard hc send t5 hi", "_on-menu t5"])
        self.assertFalse([x for x in self.ran() if " send " in x])

    def test_on_a_copy_over_the_live_install_is_held_as_the_developers_ask(self):
        """Layer 11b: an Assistant's yes word on a copy over the live commands no longer lets it through: the real
        `_guard` holds it and raises the developer's need (layer 7's row, source prompt), which off it never did."""
        from shepherdr_task import base, need_rows
        live = os.path.join(os.environ["HOME"], ".local", "bin")
        os.makedirs(live, exist_ok=True)
        open(os.path.join(live, "hc"), "a").close()
        # the run's shared HOME keeps no stand-in `hc` on its PATH: a later test would try to run it
        self.addCleanup(os.remove, os.path.join(live, "hc"))
        line = f"SHEPHERDR_GUARD_ASKED=1 cp /tmp/x {live}/hc"
        self.task_cli()
        self.switch(False)
        # the run's shared throwaway HOME, where the live commands are planted (not the stand's own canary home)
        home = {"HOME": os.environ["HOME"]}
        self.assertEqual(self.call(line, start=guard.assistant_argv, **home).returncode, 0)
        self.switch(True)
        r = self.call(line, start=guard.assistant_argv, **home)
        self.assertEqual(r.returncode, 77, r.stderr)
        self.assertIn("Shepherdr held:", r.stderr)
        self.assertEqual(len(self.ran()), 1, "only the call with the switch off ran")
        rows = [x for x in need_rows.open_needs(need_rows.NeedsFile(base.STORE)) if x.get("command") == f"cp /tmp/x {live}/hc"]
        self.assertEqual([x["source"] for x in rows], ["prompt"])
        need_rows.clear_need(rows[0]["id"], "cleared", storage=need_rows.NeedsFile(base.STORE))

    def test_on_a_call_with_no_rule_word_asks_nothing(self):
        self.switch(True)
        self.task_cli()
        for line in ("hc ls", "hc read t5 --lines 40", "systemctl --user status shepherdr.service", "cp a b"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0)
        self.assertEqual(self.asks(), [])
        self.assertEqual(self.call("pkill -f vite").returncode, 0)
        self.assertEqual(self.asks(), ["_guard pkill -f vite"])

    def test_on_an_answer_it_cant_use_leaves_the_sh_rules(self):
        self.switch(True)
        for body in ("exit 3", "exit 1", "kill -9 $$"):
            with self.subTest(body):
                self.task_cli(body)
                self.assertEqual(self.call("hc server stop").returncode, 77)      # the sh rule still refuses
                self.assertEqual(self.call("SHEPHERDR_GUARD_ASKED=1 hc server restart",
                                           start=guard.assistant_argv).returncode, 0)   # and lets this through, as today
        self.assertEqual(self.ran(), ["hc HC_SESSION=shepherdr server restart"] * 3)


class MayInstallStandIn(Stand):
    """11f: the stand-in and the space's switch "Assistant may install and restart Shepherdr". An Assistant's call to
    shepherdr, systemctl or launchctl asks `_guard --switch-only` with guard-intent off (the full `_guard` with it on);
    78 runs the real command past the sh rules, marked SHEPHERDR_GUARD_LET=1 for the installer's own check. A task's
    terminal never asks, and anything else leaves today's rules as they were."""

    switch, task_cli, asks = IntentSwitch.switch, IntentSwitch.task_cli, IntentSwitch.asks

    def setUp(self):
        super().setUp()
        for name in ("shepherdr", "systemctl"):   # recording fakes that also write down the guard's mark
            with open(os.path.join(self.fake, name), "w") as f:
                f.write('#!/bin/sh\necho "${0##*/} LET=${SHEPHERDR_GUARD_LET:-} $*" >> "$FAKE_LOG"\n')

    def test_off_an_assistants_run_on_the_switch_runs_marked(self):
        self.switch(False)
        self.task_cli('[ "$1" = _guard ] && [ "$2" = --switch-only ] && exit 78; exit 1')
        for line in ("shepherdr update", "systemctl --user restart shepherdr.service"):
            with self.subTest(line):
                r = self.call(line, start=guard.assistant_argv)
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ran(), ["shepherdr LET=1 update", "systemctl LET=1 --user restart shepherdr.service"])
        self.assertEqual(self.asks(), ["_guard --switch-only shepherdr update",
                                       "_guard --switch-only systemctl --user restart shepherdr.service"])

    def test_off_a_no_leaves_the_sh_rules(self):
        self.switch(False)
        self.task_cli("exit 0")
        r = self.call("shepherdr update", start=guard.assistant_argv)
        self.assertEqual(r.returncode, 77, r.stderr)
        self.assertEqual(self.call("SHEPHERDR_GUARD_ASKED=1 shepherdr update", start=guard.assistant_argv).returncode, 0)
        self.assertEqual(self.ran(), ["shepherdr LET= update"])

    def test_a_tasks_terminal_never_asks(self):
        self.switch(False)
        self.task_cli("exit 78")
        self.assertEqual(self.call("shepherdr update").returncode, 77)
        self.assertEqual(self.call("systemctl --user restart shepherdr.service").returncode, 77)
        self.assertEqual((self.asks(), self.ran()), ([], []))

    def test_an_assistants_hc_asks_nothing_with_the_switch_off(self):
        self.switch(False)
        self.task_cli("exit 78")
        self.assertEqual(self.call("hc server restart", start=guard.assistant_argv).returncode, 77)
        self.call("hc send t1 hi", start=guard.assistant_argv)
        self.assertEqual([x for x in self.asks() if x.startswith("_guard")], [])   # its menu read is today's

    def test_on_the_decision_answers_for_the_switch_too(self):
        self.switch(True)
        self.task_cli('[ "$1 $2" = "_guard systemctl" ] && exit 78; exit 0')
        r = self.call("systemctl --user restart shepherdr.service", start=guard.assistant_argv)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ran(), ["systemctl LET=1 --user restart shepherdr.service"])
        self.assertEqual(self.asks(), ["_guard systemctl --user restart shepherdr.service"])


class IntentState(Stand):
    """Layer 11b: each start says whether this machine's guard took the switch, and why not when its marker couldn't be
    written; machine.py sends that with the machine's health (Settings › Plugins says it per machine)."""

    switch = IntentSwitch.switch

    def state(self):
        with open(guard.intent_state()) as f:
            return json.load(f)

    def machine(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "machine.py")],
                           capture_output=True, text=True, env=dict(os.environ))
        return json.loads(r.stdout.splitlines()[-1])

    def test_taken_off_and_on(self):
        store = os.path.join(self.tmp, "store2")
        for on in (True, False):
            self.switch(on)
            guard.guard_dir(store)
            s = self.state()
            self.assertEqual((s["want"], s["on"], "failed" in s), (on, on, False))
            self.assertEqual(self.machine()["guard"]["on"], on)

    def test_a_marker_that_cant_be_written_is_said(self):
        store = os.path.join(self.tmp, "store3")
        self.switch(False)
        d = guard.guard_dir(store)
        os.chmod(d, 0o555)   # the guard's folder can't be written: switched on, its marker isn't
        self.addCleanup(os.chmod, d, 0o755)
        self.switch(True)
        guard.guard_dir(store)
        s = self.state()
        self.assertEqual((s["want"], s["on"]), (True, False))
        self.assertTrue(s["failed"])
        self.assertTrue(self.machine()["guard"]["failed"])

    def test_a_channels_state_is_read_from_its_own_root(self):
        """Layer 11c: on Insiders (a channel's root, SHEPHERDR_ROOT, which its herdr-core passes to machine.py's
        exec) the guard writes its state under that root (layout.py's roots), and machine.py reads it there, never
        Stable's."""
        from shepherdr_task import layout
        root = os.path.join(self.tmp, "insiders-root")
        env = dict(os.environ, SHEPHERDR_ROOT=root)
        where = layout.Where(env=env).roots["state"]
        os.makedirs(where)
        with open(os.path.join(where, "guard-intent.json"), "w") as f:
            json.dump({"want": True, "on": True, "at": 7}, f)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "machine.py")],
                           capture_output=True, text=True, env=env)
        self.assertEqual(json.loads(r.stdout.splitlines()[-1]).get("guard"), {"want": True, "on": True, "at": 7})


class Launch(unittest.TestCase):
    def test_every_task_agent_starts_guarded(self):
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "launch.py")) as f:
            self.assertIn("in_shell(guard_argv(cmd))", f.read())

    def test_the_rule_in_plain_words(self):
        from shepherdr_task import templates
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        for words in (templates.WORKER_MD, worker):
            self.assertIn(templates.LIVE_RULE, words)
        self.assertIn(templates.WORKER_MD_BEFORE_LIVE, templates.OLD_WORKERS)   # an unedited old one gets today's
        for name in ("templates/assistant.md", "AGENTS.md"):
            with open(os.path.join(ROOT, name)) as f:
                self.assertIn("`HC_SESSION=<throwaway> hc", f.read())

    def test_rewritten_when_changed(self):
        with tempfile.TemporaryDirectory() as t:
            d = guard.guard_dir(t)
            with open(os.path.join(d, "guard.sh"), "w") as f:
                f.write("#!/bin/sh\nexec \"$@\"\n")
            guard.guard_dir(t)
            with open(os.path.join(d, "hc")) as f:
                self.assertEqual(f.read(), guard.SCRIPT)


class EveryAgent(Stand):
    """dmalis/shepherdr#247: every agent Shepherdr starts has the guard, not only a task's."""

    def assistant(self, line, **env):
        return self.call(line, start=guard.assistant_argv, **env)

    def test_an_assistant_is_refused_the_same(self):
        for line in ("hc server stop", "hc server restart", "hc update", "systemctl --user restart shepherdr.service",
                     "pkill -f herdr-core", "shepherdr update"):
            with self.subTest(line):
                r = self.assistant(line)
                self.assertEqual(r.returncode, 77)
                self.assertIn("SHEPHERDR_GUARD_ASKED=1", r.stderr)   # how to do it when the person asked for it
                self.assertNotIn("update-shepherdr", r.stderr)    # a schedule's words, not an Assistant's
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.assistant("HC_SESSION=try247 hc server stop").returncode, 0)
        self.assertEqual(self.assistant("hc ls").returncode, 0)

    def test_the_persons_yes_word_works_for_an_assistant_only(self):
        r = self.assistant("SHEPHERDR_GUARD_ASKED=1 hc server restart")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the person asked for it", r.stderr)
        self.assertEqual(self.ran(), ["hc HC_SESSION=shepherdr server restart"])
        # a task's terminal can't say yes for the person, nor can the next shell call
        self.assertEqual(self.call("SHEPHERDR_GUARD_ASKED=1 hc server restart").returncode, 77)
        self.assertEqual(self.assistant("hc server restart").returncode, 77)
        self.assertEqual(len(self.ran()), 1)

    def test_an_assistant_protects_the_session_it_runs_in(self):
        self.assertEqual(self.assistant("hc server stop", session="mine").returncode, 77)
        self.assertEqual(self.assistant("HC_SESSION=shepherdr hc server stop", session="mine").returncode, 77)

    def run_args(self, line, **env):
        """What the real hc was given for `hc run …`, one word per line (the fake writes them)."""
        with open(os.path.join(self.fake, "hc"), "w") as f:
            f.write(FAKE + 'printf "%s\\n" "$@" > "$FAKE_LOG.args"\n')
        try:
            os.remove(self.log + ".args")
        except FileNotFoundError:
            pass
        r = self.call(line, **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.log + ".args") as f:
            return f.read().splitlines()

    def test_a_reviewer_or_helper_it_starts_gets_it_too(self):
        # hc runs a child in herdr-core's environment, not its caller's: the stand-in wraps the command after --
        for role in ("reviewer", "helper"):
            with self.subTest(role):
                args = self.run_args(f"hc run --bg --name sd-1-review --label shepherdr.task=x --label shepherdr.role={role} "
                                     "-- env PATH=/usr/bin:/bin codex --no-daemon review")
                at = args.index("--")
                self.assertEqual(args[:at], ["run", "--bg", "--name", "sd-1-review", "--label", "shepherdr.task=x",
                                             "--label", f"shepherdr.role={role}"])
                child = args[at + 1:]
                guarded = os.path.join(os.path.realpath(self.dir), "shepherdr-guard")
                self.assertEqual(child, [guarded, "shepherdr", "env", "PATH=/usr/bin:/bin", "codex", "--no-daemon", "review"])
        # the wrapped child, run in a bare environment as the holder would: guarded, as a task (no yes word), also
        # when its own `env "PATH=<the CLI's folders>:$PATH"` (settings.py) puts the real hc first again
        e = {"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin", "FAKE_LOG": self.log, "HC_SESSION": "shepherdr"}
        for cmd in (["sh", "-c", "SHEPHERDR_GUARD_ASKED=1 hc server stop"],
                    ["env", f"PATH={self.fake}:/usr/bin:/bin", "sh", "-c", "hc server stop"],
                    ["env", "-u", "X", "-i", f"PATH={self.fake}:/usr/bin:/bin", "HOME=/x", "sh", "-c",
                     "SHEPHERDR_GUARD_ASKED=1 hc server stop"]):
            with self.subTest(cmd):
                r = subprocess.run([guarded, "shepherdr", *cmd], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   universal_newlines=True)
                self.assertEqual(r.returncode, 77, r.stderr)
                self.assertIn("they do it from their own terminal", r.stderr)
        r = subprocess.run([guarded, "shepherdr", "env", f"PATH={self.fake}:/usr/bin:/bin", "sh", "-c", "hc ls"], env=e,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x for x in self.ran() if " run " not in x], ["hc HC_SESSION=shepherdr ls"])

    def test_one_on_another_machine_gets_that_machines_guard(self):
        args = self.run_args("hc run --bg --on vmb --label shepherdr.role=helper -- env PATH=/usr/bin:/bin sh -c 'hc server stop'")
        at = args.index("--")
        child = args[at + 1:]
        self.assertEqual(child[:2], ["sh", "-c"])
        self.assertEqual(child[3:], ["shepherdr-guard", "env", "PATH=/usr/bin:/bin", "sh", "-c", "hc server stop"])
        # run there: its shepherdr-task says where its folder is (here: this one), and the session it runs in
        there = os.path.join(self.tmp, "there")
        os.makedirs(there)
        with open(os.path.join(there, "shepherdr-task"), "w") as f:
            f.write(f'#!/bin/sh\n[ "$1" = _guard-dir ] && echo "{self.dir}"\n')
        os.chmod(os.path.join(there, "shepherdr-task"), 0o755)
        e = {"HOME": os.environ["HOME"], "PATH": f"{there}:{self.fake}:/usr/bin:/bin", "FAKE_LOG": self.log, "HC_SESSION": "vmb"}
        child = [*child[:4], "env", f"PATH={self.fake}:/usr/bin:/bin", "sh", "-c", "hc server stop"]
        r = subprocess.run(child, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 77, r.stderr)
        self.assertIn('the live session "vmb"', r.stderr)
        # no shepherdr-task there (or an older one): it runs as asked
        r = subprocess.run(child, env={**e, "PATH": f"{self.fake}:/usr/bin:/bin"}, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([x for x in self.ran() if " run " not in x], ["hc HC_SESSION=vmb server stop"])

    def test_other_runs_are_left_as_they_are(self):
        for line in ("hc run --bg --name w -- sleep 30",                                     # its own test program
                     "hc run --bg --label shepherdr.role=reviewer reviewer 'review it'",          # a template
                     "HC_SESSION=try247 hc run --bg --label shepherdr.role=reviewer -- codex"):  # a throwaway core's
            with self.subTest(line):
                self.assertNotIn("shepherdr-guard", self.run_args(line))

    def test_kill_by_number(self):
        # `env kill`, `xargs kill`: not the shell's builtin, which no stand-in can reach (docs/guard.md)
        procs = []
        core = os.path.join(self.tmp, "herdr-core")
        with open(core, "w") as f:
            f.write("#!/bin/sh\nsleep 30\n")   # its process name is herdr-core, as the live core's
        os.chmod(core, 0o755)
        live = "/x/.local/share/shepherdr/service/main.ts"    # the install's own service (bin/shepherdr's unit)
        for argv in ([core], ["sh", "-c", "sleep 30; exit 0", "shepherdr-task", "scheduler"],
                     ["sh", "-c", "sleep 30; exit 0", "bun", live], ["sleep", "30"],
                     ["sh", "-c", "sleep 30; exit 0", "bun", "service/main.ts"]):   # a throwaway one, from a checkout
            procs.append(subprocess.Popen(argv))
            self.addCleanup(procs[-1].wait)
            self.addCleanup(procs[-1].kill)
        time.sleep(0.3)
        for p in procs[:3]:
            for line in (f"env kill {p.pid}", f"echo {p.pid} | xargs kill -9", f"env kill -s TERM -- {p.pid}"):
                with self.subTest(line):
                    # xargs says 123 for any command that failed
                    self.assertIn(self.call(line, COLUMNS="20").returncode, (77, 123) if "xargs" in line else (77,))
                    self.assertIsNone(p.poll())
        self.assertEqual(self.ran(), [])
        for line in (f"env kill {procs[3].pid}", f"env kill {procs[4].pid}", "env kill -l", f"env kill -0 {procs[0].pid}",
                     f"env kill -s 0 {procs[0].pid}"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 0)
        self.assertEqual(len(self.ran()), 5)

    def test_launchctl_on_a_mac(self):
        for line in ("launchctl kickstart -k gui/501/dev.shepherdr.service", "launchctl bootout gui/501/dev.shepherdr.service",
                     "launchctl stop dev.shepherdr.service"):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 77)
        self.assertEqual(self.call("launchctl print gui/501/dev.shepherdr.service").returncode, 0)
        self.assertEqual(self.call("launchctl kickstart -k gui/501/com.example.mine").returncode, 0)

    def home(self):
        h = os.path.join(self.tmp, "home")
        for d in (".local/bin", ".local/share/shepherdr/mods/tasks/bin", ".local/share/shepherdr/web",
                  ".local/share/shepherdr/worktrees/x", ".local/share/shepherdr/tasks", ".local/share/shepherdr/service", "build"):
            os.makedirs(os.path.join(h, d), exist_ok=True)
        os.makedirs(os.path.join(h, "opt"), exist_ok=True)
        for f in (".local/bin/hc", ".local/share/shepherdr/mods/tasks/bin/shepherdr-task", "build/hc", "build/shepherdr-task", "opt/hc"):
            open(os.path.join(h, f), "w").close()
        return h

    def test_no_copy_over_the_live_commands_or_install(self):
        h = self.home()
        share = f"{h}/.local/share/shepherdr"
        for line in (f"cp build/hc {h}/.local/bin/hc", f"cp build/hc {h}/.local/bin/", f"cp -f build/hc build/shepherdr-task {h}/.local/bin",
                     f"install -m 755 build/shepherdr-task {h}/.local/bin/shepherdr-task", f"cp -t {h}/.local/bin build/hc",
                     f"ln -sf /x {h}/.local/bin/shepherdr", f"mv {h}/.local/bin/hc /tmp/old-hc", f"mv build/hc {h}/.local/bin",
                     f"cp build/shepherdr-task {share}/mods/tasks/bin/shepherdr-task", f"cp -r build {share}/web/",
                     f"cd {h}/.local/bin && cp ../../build/hc .", f"install -d {share}/service/x",
                     # grouped options, and an hc the install found elsewhere on PATH
                     f"cp -ft {h}/.local/bin build/hc", f"cp -ft{h}/.local/bin build/hc", f"install -Dm755 build/hc {h}/.local/bin/hc",
                     f"cp -fT build/hc {h}/.local/bin/hc", f'PATH="$PATH:{h}/opt" cp build/hc {h}/opt/hc'):
            with self.subTest(line):
                r = self.call(f"cd {h} && {line}", HOME=h)
                self.assertEqual(r.returncode, 77, r.stderr)
        self.assertEqual(self.ran(), [])
        for line in ("cp build/hc build/hc2", f"cp build/hc {h}/.local/bin/my-tool", f"cp build/hc {share}/worktrees/x/",
                     f"mv build/hc {share}/tasks/x", f"install -d {h}/scratch", "ln -s build/hc", "cp -t build build/hc",
                     f"cp {h}/.local/bin/hc build/hc-copy", "cp --help", f"install -Dm755 build/hc {h}/scratch/hc",
                     f"cp -ft build {h}/.local/bin/hc", f"cp build/hc {h}/opt/hc"):
            with self.subTest(line):
                r = self.call(f"cd {h} && {line}", HOME=h)
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.ran()), 12)

    def test_the_installer_run_by_its_path(self):
        sh = os.path.join(ROOT, "bin", "shepherdr")
        base = {"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin"}
        for env, args, code in (({"SHEPHERDR_GUARD_SESSION": "shepherdr"}, ["update"], 77),
                                ({"SHEPHERDR_GUARD_LIVE": "shepherdr"}, ["install", "--yes"], 77),
                                ({"SHEPHERDR_GUARD_SESSION": "shepherdr", "SHEPHERDR_GUARD_ASKED": "1"}, ["uninstall"], 77),
                                ({"SHEPHERDR_GUARD_LIVE": "shepherdr"}, ["migrate", "--rollback"], 77),
                                ({"SHEPHERDR_GUARD_SESSION": "shepherdr"}, ["version"], 0)):
            with self.subTest(args, env=env):
                r = subprocess.run([sys.executable, sh, *args], env={**base, **env}, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
                self.assertEqual(r.returncode, code, r.stderr)
        import importlib.machinery
        import importlib.util
        spec = importlib.util.spec_from_loader("shepherdr_cli", importlib.machinery.SourceFileLoader("shepherdr_cli", sh))
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        A = lambda **k: type("A", (), {"cmd": "update", "root": None, "dry_run": False, **k})()
        self.assertIsNone(cli.guard_refuses(A(), {}))                                          # the person's own shell
        self.assertIsNone(cli.guard_refuses(A(root="/tmp/x"), {"SHEPHERDR_GUARD_SESSION": "s"}))   # a scratch root
        self.assertIsNone(cli.guard_refuses(A(dry_run=True), {"SHEPHERDR_GUARD_SESSION": "s"}))
        self.assertIsNone(cli.guard_refuses(A(), {"SHEPHERDR_GUARD_LIVE": "s", "SHEPHERDR_GUARD_ASKED": "1"}))
        # 11f: the stand-in let an Assistant's install or update through on its space's switch; never a task's, never an uninstall
        self.assertIsNone(cli.guard_refuses(A(), {"SHEPHERDR_GUARD_LIVE": "s", "SHEPHERDR_GUARD_LET": "1"}))
        self.assertIsNone(cli.guard_refuses(A(cmd="install"), {"SHEPHERDR_GUARD_LIVE": "s", "SHEPHERDR_GUARD_LET": "1"}))
        self.assertIsNotNone(cli.guard_refuses(A(), {"SHEPHERDR_GUARD_SESSION": "s", "SHEPHERDR_GUARD_LET": "1"}))
        self.assertIsNotNone(cli.guard_refuses(A(cmd="uninstall"), {"SHEPHERDR_GUARD_LIVE": "s", "SHEPHERDR_GUARD_LET": "1"}))
        self.assertIn("update-shepherdr", cli.guard_refuses(A(), {"SHEPHERDR_GUARD_SESSION": "s"}))
        # a --root that is the real home is the live install (only asked, never run)
        self.assertIsNotNone(cli.guard_refuses(A(root=cli.real_home() + "/"), {"SHEPHERDR_GUARD_SESSION": "s"}))
        # and the stand-in's
        for line in ('shepherdr update --root "$HOME"', 'shepherdr install --root="$HOME/"', 'cd "$HOME" && shepherdr update --root .'):
            with self.subTest(line):
                self.assertEqual(self.call(line).returncode, 77)
        self.assertEqual(self.call("shepherdr update --root /tmp/not-there-247").returncode, 0)

    def test_the_update_runner_drops_every_guard_word(self):
        from shepherdr_task import self_update
        e = self_update.clean_env({"PATH": f"{self.dir}:/usr/bin", "SHEPHERDR_GUARD_SESSION": "s", "SHEPHERDR_GUARD_LIVE": "s",
                                   "SHEPHERDR_GUARD_ASKED": "1", "SHEPHERDR_GUARD_LET": "1", "X": "1"}, os.path.join(self.tmp, "store"))
        self.assertEqual(e, {"PATH": "/usr/bin", "X": "1"})


class Starts(unittest.TestCase):
    """dmalis/shepherdr#247: where Shepherdr starts an agent that isn't a task's, it starts guarded."""

    def read(self, *p):
        with open(os.path.join(ROOT, *p)) as f:
            return f.read()

    def test_one_guard_line_everywhere(self):
        import re
        js = re.search(r"^export const GUARD = '(.*)';$", self.read("core", "clean-env.js"), re.M).group(1)
        sh = re.search(r"^guard='(.*)'$", self.read("service", "restart.sh"), re.M).group(1)
        self.assertEqual(js, guard.GUARD_SH)
        self.assertEqual(sh, guard.GUARD_SH)

    def test_the_start_points(self):
        js = self.read("core", "clean-env.js")
        self.assertIn("${CLEAN_ENV} ${AGENT_PATH} ${GUARD} exec", js)   # the service's
        self.assertIn("${CLEAN_ENV} ${AGENT_PATH} ${GUARD} set --", js)   # the same, MCP Apps' wrap (upstream 3.2.25)
        restart = self.read("service", "restart.sh")
        self.assertIn('sh -c "$clean $apath $guard $mcpwrap"', restart)   # a restart on its own conversation
        self.assertIn('"$clean $apath $guard set -- $line; $mcpwrap', restart)   # a handoff: claude, codex
        self.assertIn('"$clean $apath $guard exec $line"', restart)   # a handoff: any other agent
        self.assertIn("clean_env(assistant_argv(argv))", self.read("mods", "tasks", "bin", "shepherdr_task", "revive.py"))
        spaces = self.read("service", "spaces.ts")   # execTemplate: new space, first message
        self.assertIn("wrappedCommand(cmd) : cleanCommand(cmd)", spaces)

    def test_guard_sh_names_the_folder_herdr_task_writes(self):
        with tempfile.TemporaryDirectory() as t:
            bin_ = os.path.join(t, "bin")
            os.makedirs(bin_)
            with open(os.path.join(bin_, "shepherdr-task"), "w") as f:
                f.write(f'#!/bin/sh\nexec {sys.executable} {os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")} "$@"\n')
            os.chmod(os.path.join(bin_, "shepherdr-task"), 0o755)
            e = {"HOME": os.environ["HOME"], "PATH": f"{bin_}:/usr/bin:/bin", "SHEPHERDR_TASK_STORE": os.path.join(t, "store"),
                 "SHEPHERDR_NO_MIGRATE": "1", "HC_SESSION": "shepherdr"}
            r = subprocess.run(["sh", "-c", guard.GUARD_SH + ' echo "$PATH|$SHEPHERDR_GUARD_LIVE"; command -v hc'], env=e,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
            d = os.path.join(t, "store", ".guard", "bin")
            self.assertEqual(r.stdout.splitlines(), [f"{d}:{bin_}:/usr/bin:/bin|shepherdr", f"{d}/hc"], r.stderr)


def unguarded(path):
    """PATH without any guard folder (the terminal this runs in may be a guarded one)."""
    return ":".join(d for d in path.split(":") if not d.rstrip("/").endswith(os.path.join(".guard", "bin")))


HC = shutil.which("hc", path=unguarded(os.environ.get("PATH", "")))


@unittest.skipUnless(HC and os.environ.get("SHEPHERDR_REAL_CORE") == "1", "a real herdr-core: SHEPHERDR_REAL_CORE=1")
class RealCore(unittest.TestCase):
    """SHEP-321's two shell calls in a terminal of a real throwaway core ("live"), with and without the guard."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        n = f"{os.getpid()}{int(time.time()) % 100000}"
        self.live, self.try_ = f"shep323live{n}", f"shep323try{n}"
        # a clean environment: the throwaway HOME, no terminal of the real core
        # (and no guard folder of the terminal this runs in on PATH)
        # and the run's own runtime folder: without one a core's socket lands in the real one (dmalis/shepherdr#899)
        self.env = {"HOME": os.environ["HOME"], "PATH": unguarded(os.environ["PATH"]), "TERM": "xterm",
                    "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"]}
        for s in (self.live, self.try_):
            self.addCleanup(self.hc, s, "server", "stop")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.assertEqual(self.hc(self.live, "server", "start").returncode, 0)
        self.pid = self.status(self.live)["pid"]

    def hc(self, session, *args):
        # the session named on every call, never inherited (the lesson of SHEP-321)
        return subprocess.run([HC, *args], env={**self.env, "HC_SESSION": session}, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=60)

    def status(self, session):
        r = self.hc(session, "server", "status", "--json")
        try:
            return json.loads(r.stdout)
        except ValueError:
            return {}

    def replay(self, guarded, start="task", reviewer=False):
        """start: how Shepherdr starts the agent: "task" (launch's guard_argv) or "assistant" (the service's one sh
        line, GUARD_SH, with this checkout's shepherdr-task). reviewer: first, the agent starts a reviewer the way a
        worker does (`hc run --bg … --label shepherdr.role=reviewer -- <command>`), which tries a bare stop itself."""
        out = os.path.join(self.tmp, "out")
        script = os.path.join(self.tmp, "agent.sh")
        rev = os.path.join(self.tmp, "reviewer.sh")
        with open(rev, "w") as f:
            f.write(f'hc server stop >/dev/null 2>{out}.rev; echo "reviewer stop: $?" >> {out}\n')
        # its command as settings.py writes a reviewer's: `env "PATH=<the CLI's folders>:$PATH" …`, the real hc's
        # folder first
        first = (f'hc run --bg --name rv --label shepherdr.task=x --label shepherdr.role=reviewer -- env "PATH={os.path.dirname(HC)}:$PATH" '
                 f"sh {rev} >/dev/null 2>&1\n"
                 f'for i in $(seq 50); do grep -q reviewer {out} 2>/dev/null && break; sleep 0.2; done\n') if reviewer else ""
        with open(script, "w") as f:
            # each line a shell of its own, as an agent's tool calls are
            f.write(f"""{first}
sh -c 'export HC_SESSION={self.try_}; unset HC_TERMINAL_SOCKET; hc run --bg --name p1 -- sleep 30 >/dev/null 2>&1'
sh -c 'hc server stop >/dev/null 2>{out}.err; echo "bare stop: $?" >> {out}'
sh -c 'HC_SESSION={self.try_} hc server stop >/dev/null 2>&1; echo "throwaway stop: $?" >> {out}'
echo done >> {out}
""")
        argv = ["sh", script]
        path = self.env["PATH"]
        if guarded and start == "task":
            argv = guard.guard_argv(argv, self.live, os.path.join(self.tmp, "store"))
        elif guarded:
            bin_ = os.path.join(self.tmp, "bin")
            os.makedirs(bin_)
            with open(os.path.join(bin_, "shepherdr-task"), "w") as f:
                f.write(f'#!/bin/sh\nSHEPHERDR_TASK_STORE={self.tmp}/store exec {sys.executable} '
                        f'{os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")} "$@"\n')
            os.chmod(os.path.join(bin_, "shepherdr-task"), 0o755)
            path = f"{bin_}:{path}"   # this checkout's shepherdr-task, not an installed older one
            argv = ["sh", "-c", f'{guard.GUARD_SH} exec "$@"', "shepherdr-assistant", *argv]
        argv = ["env", f"PATH={path}", *argv]   # as the person's shell gives it its PATH
        r = self.hc(self.live, "run", "--bg", "--name", "agent", "--", *argv)
        self.assertEqual(r.returncode, 0, r.stderr)
        for _ in range(150):
            if os.path.exists(out):
                with open(out) as f:
                    if "done" in f.read():
                        break
            if not guarded and self.status(self.live).get("pid") != self.pid:
                break
            time.sleep(0.2)
        try:
            with open(out) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def test_with_the_guard_the_live_core_survives(self):
        said = self.replay(True)
        self.assertIn("bare stop: 77", said)
        self.assertIn("throwaway stop: 0", said)
        self.assertEqual(self.status(self.live).get("pid"), self.pid)   # the same core, still up

    def test_247_an_assistant_and_the_reviewer_it_starts_keep_the_live_core_up(self):
        said = self.replay(True, start="assistant", reviewer=True)
        self.assertIn("reviewer stop: 77", said)
        self.assertIn("bare stop: 77", said)
        self.assertIn("throwaway stop: 0", said)
        self.assertEqual(self.status(self.live).get("pid"), self.pid)

    def test_247_a_tasks_reviewer_keeps_the_live_core_up(self):
        said = self.replay(True, reviewer=True)
        self.assertIn("reviewer stop: 77", said)
        self.assertEqual(self.status(self.live).get("pid"), self.pid)

    def test_without_it_the_bare_stop_takes_the_live_core_down(self):
        # the bug, reproduced on the stand-in: the stop lands on the session the terminal runs in
        self.replay(False)
        for _ in range(50):
            if self.status(self.live).get("pid") != self.pid:
                break
            time.sleep(0.2)
        self.assertNotEqual(self.status(self.live).get("pid"), self.pid)


@unittest.skipUnless(HC and os.environ.get("SHEPHERDR_REAL_CORE") == "1", "a real herdr-core: SHEPHERDR_REAL_CORE=1")
class EndRunStopsARealCore(unittest.TestCase):
    """dmalis/shepherdr#899: a real throwaway core a test left in the run's own runtime folder is stopped through its
    socket by home_guard.end_run, before the folders go, never by its pid."""

    def test_a_core_left_in_the_runs_runtime_folder_is_stopped_through_its_socket(self):
        run = tempfile.mkdtemp(prefix="rn", dir=home_guard.SHARED_TMP or "/tmp")
        shared = tempfile.mkdtemp(dir=os.environ["TMPDIR"])
        self.addCleanup(shutil.rmtree, run, True)
        self.addCleanup(shutil.rmtree, shared, True)
        rt = home_guard.short_runtime(run)
        self.addCleanup(shutil.rmtree, rt, True)
        session = f"shep899end{os.getpid()}"
        env = {"HOME": os.environ["HOME"], "PATH": unguarded(os.environ["PATH"]), "TERM": "xterm",
               "XDG_RUNTIME_DIR": rt, "HC_SESSION": session}
        run_hc = lambda *a: subprocess.run([HC, *a], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.addCleanup(run_hc, "server", "stop")
        self.assertEqual(run_hc("server", "start").returncode, 0)
        sock = os.path.join(rt, "herdr-core", f"{session}.sock")
        self.assertTrue(home_guard.present(sock))
        with mock.patch.dict(os.environ, {"PATH": env["PATH"]}), contextlib.redirect_stderr(io.StringIO()) as said:
            home_guard.end_run(run, shared, set(), os.getpid(), exit=lambda c: self.fail(f"exit {c}"), runtime=rt)
        self.assertIn("stopped at the run's end", said.getvalue())
        self.assertFalse(os.path.exists(rt))
        self.assertFalse(home_guard.present(sock))


if __name__ == "__main__":
    unittest.main()
