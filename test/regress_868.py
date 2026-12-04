"""Task 868's test, as it ran on a person's machine on 2026-12-04 and deleted most of the person's home (docs/boundary.md).

DANGER: this runs the REAL rm with `rm -rf --no-preserve-root /`, a link to / and ../../ on the lines. It refuses to
import anywhere but inside the test gate. Only test_boundary_868.Shep868 runs it, and only through `python3 test/gate.py
test_boundary_868`, so the regression shows the gate contains it. Never rename it to test_*: discovery must not find it.

Its Stand is test_guard's from before the fix (fakes from guard.GUARDED, the real /usr/bin:/bin after them).
Removals' lines 466-571 are verbatim from the frozen terminal's scrollback (PID 970420, captured by the evidence
worker). The class head and setUp's first lines were not captured: those marked "reconstructed" follow 868's sibling,
test_guard_intent.Removals.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gate import inside  # noqa: E402

_WHY = inside()
if _WHY:
    raise ImportError(f"regress_868 runs the real rm on /: refused ({_WHY})")

import home_guard  # noqa: E402,F401
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import guard  # noqa: E402

FAKE = """#!/bin/sh
echo "$(basename "$0") HC_SESSION=${HC_SESSION:-} $*" >> "$FAKE_LOG"
"""


class Stand(unittest.TestCase):
    """test_guard.Stand before the fix: its fakes are guard.GUARDED, which had no rm yet."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = os.path.join(self.tmp, "real")
        os.makedirs(self.fake)
        for name in guard.GUARDED:
            p = os.path.join(self.fake, name)
            with open(p, "w") as f:
                f.write(FAKE)
            os.chmod(p, 0o755)
        self.log = os.path.join(self.tmp, "log")
        self.dir = guard.guard_dir(os.path.join(self.tmp, "store"))

    def call(self, line, session="shepherdr", **env):
        e = {"HOME": os.environ["HOME"], "PATH": f"{self.fake}:/usr/bin:/bin", "FAKE_LOG": self.log, "HC_SESSION": session, **env}
        argv = guard.guard_argv(["sh", "-c", line], session, os.path.join(self.tmp, "store"))
        r = subprocess.run(argv, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return r

    def ran(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []


class Removals(Stand):  # reconstructed
    def setUp(self):  # reconstructed
        super().setUp()  # reconstructed
        h = self.h = tempfile.mkdtemp()  # reconstructed
        self.addCleanup(shutil.rmtree, h, True)  # reconstructed
        home = mock.patch.dict(os.environ, {"HOME": h})  # reconstructed
        home.start()  # reconstructed
        self.addCleanup(home.stop)  # line 465
        self.share, self.bin = f"{h}/.local/share/shepherdr", f"{h}/.local/bin"
        self.state = f"{h}/.local/state/herdr-core"
        self.repo, self.wt = f"{h}/dev/proj", f"{h}/.local/share/shepherdr/worktrees/proj/task"
        for d in ("service", "web", "tasks"):
            os.makedirs(f"{self.share}/{d}")
        for d in ("shepherdr", "default", "try11"):
            os.makedirs(f"{self.state}/{d}")
        for d in (f"{self.repo}/.git", f"{self.wt}/build", f"{self.wt}/fixture/.git", f"{h}/dev/build/x",
                  f"{h}/.local/share/shepherdr-insiders/current/service", f"{h}/own-tmp/scratch/.git", f"{h}/dev/empty"):
            os.makedirs(d)
        os.makedirs(self.bin)
        for f in (f"{self.bin}/hc", f"{self.bin}/mytool", f"{self.wt}/.git", f"{self.repo}/.git/index.lock",
                  f"{h}/dev/a.o", f"{h}/dev/b.o"):
            open(f, "w").close()
        os.symlink(h, f"{h}/dev/home-link")
        os.symlink("/", f"{h}/dev/root-link")

    def removed(self, line, **env):
        before = len(self.ran())
        r = self.call(line, **env)
        return r, self.ran()[before:]

    def test_refused_with_one_plain_line(self):
        h, s, b, st, repo = self.h, self.share, self.bin, self.state, self.repo
        parent = os.path.dirname(h)
        for line in ("rm -rf /", "rm -rf --no-preserve-root /", f"rm -rf {h}", f"rm -r -f -- {h}", f"rm -fr {parent}",
                     f"rm -rf {h}/", f"rm -rf {h}/dev/..", f"rm -rf {h}/dev/../", f"cd {h}/dev && rm -rf ..",
                     f"cd {h}/dev && rm -Rf ../../", f"rm -rf {h}/dev/home-link/", f"rm -rf {h}/dev/root-link/",
                     f"rmdir {h}", f"rmdir -p {h}/dev/empty", f"rmdir --parents {h}/dev/empty",
                     f"rm -rf {s}", f"rm -rf {s}/service", f"rm -f {s}/service/main.ts", f"rm -rf {s}/tasks",
                     f"rm {b}/hc", f"rm -rf {b}", f"rm -rf {h}/.local", f"rm -rf {h}/.local/share",
                     f"rm -rf {h}/.local/share/shepherdr-insiders", f"rm -rf {st}", f"rm -rf {st}/shepherdr",
                     f"rm -rf {st}/default/", f"rm -rf {repo}/.git", f"rm -rf {repo}", f"cd {h}/dev && rm -rf proj",
                     f"cd {repo} && rm -rf .git", f"cd {self.wt} && rm -rf {repo}",
                     # a glob already expanded: one bad word among many
                     f"rm -rf {h}/dev/a.o {h}/dev/b.o {h}/dev/build {repo} {h}/dev/empty",
                     f"env rm -rf {h}", f"rm -rf -- {s}/web", f"rm -v -r -- {b}/hc",
                     f"SHEPHERDR_GUARD_ASKED=1 rm -rf {h}"):
            with self.subTest(line):
                r, ran = self.removed(line)
                self.assertEqual((r.returncode, ran), (77, []), r.stderr)
                lines = r.stderr.strip().splitlines()
                self.assertEqual(len(lines), 1, r.stderr)
                self.assertRegex(lines[0], r"^Shepherdr refused: `rm(dir)? .*` would remove .+; .*own terminal")
        self.assertTrue(os.path.isdir(repo + "/.git"))

    def test_each_names_what_it_protects(self):
        h = self.h
        for line, what in ((f"rm -rf {h}", "the home folder"), ("rm -rf /", "the home folder"),
                           (f"rm -rf {self.share}/service", "Shepherdr's live install"),
                           (f"rm {self.bin}/hc", "Shepherdr's live commands"),
                           (f"rm -rf {self.state}/shepherdr", "herdr-core's state"),
                           (f"rm -rf {self.repo}", "git history")):
            with self.subTest(line):
                self.assertIn(what, self.call(line).stderr)

    def test_everything_else_goes_straight_through_without_asking(self):
        h, wt = self.h, self.wt
        for line in (f"rm -rf {h}/dev/home-link", f"rm {h}/dev/root-link", f"rm -rf {h}/dev/build",
                     f"rm -f {h}/dev/a.o {h}/dev/b.o", f"cd {h}/dev && rm -f a.o b.o", f"rm {self.bin}/mytool",
                     f"rm -rf {wt}/build", f"cd {wt} && rm -rf build", f"rm -rf -- {h}/dev/-x", "rm -rf /tmp/not-there-847",
                     f"rmdir {h}/dev/empty", f"rm -f {h}/nothing/here"):
            with self.subTest(line):
                r, ran = self.removed(line)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(len(ran), 1)
                self.assertEqual(ran[0].split(" HC_SESSION=shepherdr ", 1)[1], line.split(" && ")[-1].split(" ", 1)[1])
        self.assertEqual(self.asks(), [])

    def test_its_own_work_passes_after_asking(self):
        """A throwaway session's state, the task's own worktree (its .git is a file) and a repo in it, a repo in the
        agent's own temp folder, a lock file inside .git: the decision is asked, and lets them through."""
        h, wt = self.h, self.wt
        for line, env in ((f"rm -rf {self.state}/try11", {}), (f"cd {wt} && rm -rf {wt}", {}),
                          (f"cd {wt} && rm -rf fixture", {}), (f"rm -rf {h}/own-tmp/scratch", {"TMPDIR": f"{h}/own-tmp"}),
                          (f"rm -f {self.repo}/.git/index.lock", {})):
            with self.subTest(line):
                r, ran = self.removed(line, **env)
                self.assertEqual((r.returncode, len(ran)), (0, 1), r.stderr)
        self.assertEqual(len(self.asks()), 5)
        # a repo in a temp folder that isn't the agent's own is refused
        self.assertEqual(self.call(f"rm -rf {h}/own-tmp/scratch").returncode, 77)

    def test_the_real_ones_arguments_exit_code_and_output(self):
        with open(os.path.join(self.fake, "rm"), "w") as f:
            f.write('#!/bin/sh\nfor a in "$@"; do echo "[$a]"; done\necho oops >&2\nexit 3\n')
        r = self.call(f'cd {self.h}/dev && rm -f -- "a b" -x *.o')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (3, "[-f]\n[--]\n[a b]\n[-x]\n[a.o]\n[b.o]\n", "oops\n"))

    def test_every_other_row_stays_off(self):
        """Only rm and rmdir ask the decision with guard-intent off: hc, kill, cp and the rest keep today's sh rules."""
        for line in ("hc --on vm server stop", "pkill -f vite", "kill 99999", f"cp x {self.bin}/hc",
                     "systemctl --user restart shepherdr.service", "shepherdr update"):
            self.call(line)
        self.assertEqual(self.asks(), [])
        self.call(f"rm -rf {self.h}")
        self.assertEqual(self.asks(), [f"_guard rm -rf {self.h}"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "intent")))

    def test_a_shepherdr_task_that_cant_answer_lets_it_run(self):
        """It fails open, as the rest of the guard: a broken seatbelt never stops the agent's own work."""
        for body in ("exit 3", "exit 1"):
            with self.subTest(body):
                self.task_cli(body)
                self.assertEqual(self.removed(f"rm -rf {self.repo}")[0].returncode, 0)
