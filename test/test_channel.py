"""dmalis/shepherdr#848 (docs/specs/channels.md): which channel this Shepherdr is, and which projects it takes.

Every test works on a throwaway home and a scratch git repo (tempfile): never the person's install or projects.
"""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import channel, layout  # noqa: E402


def git(*a, cwd):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)


class Channel(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="shep-channel-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.root = layout.channel_root("insiders", self.home)
        layout.write_marker(self.root, "insiders")
        # Insiders' home folder, the test folder (layout.CHANNELS): the notes project's, marked for Insiders
        self.notes = os.path.join(self.home, "development", "shepherdr-test")
        self.other = os.path.join(self.home, "shop")
        for r in (self.notes, self.other):
            os.makedirs(r)
            git("init", "-q", cwd=r)
        git("config", "--local", "shepherdr.channel", "insiders", cwd=self.notes)
        self.plain = os.path.join(self.home, "plain")
        os.makedirs(self.plain)

    def insiders(self):
        return mock.patch.dict(os.environ, {"SHEPHERDR_ROOT": self.root, "HOME": self.home})

    def stable(self):
        env = {k: v for k, v in os.environ.items() if k != "SHEPHERDR_ROOT"}
        return mock.patch.dict(os.environ, env, clear=True)

    def test_names_and_labels(self):
        with self.insiders():
            self.assertEqual(channel.name(), "insiders")
            self.assertEqual(channel.label(), "Insiders")
            self.assertEqual(channel.app_name(), "Shepherdr Insiders")
        with self.stable():
            self.assertEqual(channel.name(), "stable")
            self.assertEqual(channel.app_name(), "Shepherdr")

    def test_insiders_takes_only_its_test_folder(self):
        """An Insiders agent never works where it could act on Stable's projects: its own home folder is the test
        folder, and a space or a task anywhere else is refused, a project marked for Insiders too."""
        marked = os.path.join(self.home, "marked")
        os.makedirs(marked)
        git("init", "-q", cwd=marked)
        git("config", "--local", "shepherdr.channel", "insiders", cwd=marked)
        words = "Shepherdr Insiders works only in ~/development/shepherdr-test."
        with self.insiders():
            self.assertEqual(layout.work_home(), self.notes)
            self.assertIsNone(channel.runs_here(self.notes))
            self.assertIsNone(channel.runs_here(os.path.join(self.notes, "not-made-yet")))
            for out in (self.home, self.home + "/", self.other, self.plain, marked, None,
                        os.path.join(self.home, "development"), self.notes + "-old"):
                self.assertEqual(channel.runs_here(out), words, out)

    def test_a_worktree_and_a_subfolder_count_as_their_repo(self):
        """A task's worktree sits under Insiders' root, outside the test folder: it counts as its repo's."""
        git("commit", "-q", "--allow-empty", "-m", "x", cwd=self.notes)
        wt = os.path.join(self.root, "worktrees", "wt")
        git("worktree", "add", "-q", wt, cwd=self.notes)
        sub = os.path.join(self.notes, "docs")
        os.makedirs(sub)
        with self.insiders():
            self.assertIsNone(channel.runs_here(wt))
            self.assertIsNone(channel.runs_here(sub))

    def test_stable_refuses_a_project_marked_for_insiders(self):
        with self.stable():
            self.assertEqual(channel.runs_here(self.notes), "This project runs on Shepherdr Insiders.")
            self.assertIsNone(channel.runs_here(self.other))
            self.assertIsNone(channel.runs_here(self.plain))

    def test_everything_is_in_the_channels_home_folder(self):
        """Insiders' Everything space is the one in its test folder; a space in ~ is not it."""
        from shepherdr_task import launch
        spaces = [{"id": "sp1", "folder": self.home}, {"id": "sp2", "folder": self.notes}]
        with self.insiders():
            self.assertEqual(launch.everything_of(spaces), "sp2")
        with mock.patch.dict(os.environ, {"HOME": self.home}), self.stable():
            self.assertEqual(launch.everything_of(spaces), "sp1")

    def test_stables_home_folder_is_its_own(self):
        """Stable's home space Assistant starts in ~, which is no project: Stable's Everything chat works there."""
        with mock.patch.dict(os.environ, {"HOME": self.home}):
            with self.stable():
                self.assertEqual(layout.work_home(), self.home)
                self.assertIsNone(channel.runs_here(self.home))
                self.assertIsNone(channel.runs_here(self.home + "/"))

    def test_a_missing_folder_is_left_to_its_caller(self):
        with self.stable():
            self.assertIsNone(channel.runs_here(os.path.join(self.home, "gone")))
            self.assertIsNone(channel.runs_here(None))

    def test_the_project_channel(self):
        self.assertEqual(channel.of_project(self.notes), "insiders")
        self.assertEqual(channel.of_project(self.other), "stable")
        git("config", "--local", "shepherdr.channel", "nightly", cwd=self.other)
        self.assertEqual(channel.of_project(self.other), "stable")   # an unknown name is Stable's, as before

    def test_a_global_git_setting_marks_no_project(self):
        """Only the repo's own setting counts: a global shepherdr.channel would move every project, and Stable would
        refuse them all."""
        g = os.path.join(self.home, "gitconfig")
        with open(g, "w") as f:
            f.write("[shepherdr]\n\tchannel = insiders\n")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": g}), self.stable():
            self.assertEqual(channel.of_project(self.other), "stable")
            self.assertIsNone(channel.runs_here(self.other))
            self.assertEqual(channel.of_project(self.notes), "insiders")


class BranchNames(unittest.TestCase):
    """An Insiders task numbers from 1 in its own store: its branch never takes one Stable's tasks have in the repo."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="shep-branch-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.repo = os.path.join(self.home, "notes")
        os.makedirs(self.repo)
        git("init", "-q", "-b", "main", cwd=self.repo)
        git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x", cwd=self.repo)
        git("branch", "task/3", cwd=self.repo)   # Stable's task 3

    def branch(self):
        from shepherdr_task import launch
        s = mock.Mock(data={"tasks": []}, loc={"folder": self.repo})
        s.ref.return_value = "NT-3"
        with mock.patch.object(launch, "settings_for", return_value={"tasks": {"branch": "task/{n}"}}):
            return launch.branch_for(s, {"id": 3, "title": "fix it"})

    def test_insiders_takes_the_next_free_name(self):
        root = layout.channel_root("insiders", self.home)
        layout.write_marker(root, "insiders")
        with mock.patch.dict(os.environ, {"SHEPHERDR_ROOT": root}):
            self.assertEqual(self.branch(), "task/3-2")

    def test_stable_keeps_its_numbered_name(self):
        env = {k: v for k, v in os.environ.items() if k != "SHEPHERDR_ROOT"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.branch(), "task/3")


PROBE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
from shepherdr_task import base, launch, task_tmp
print(json.dumps({"app_home": base.APP_HOME, "share": base.SHARE, "store": base.STORE, "worktrees": base.WORKTREES,
                  "holds": list(base.SYNC_HOLDS), "tmp_roots": task_tmp.roots(), "ask": launch.ASK_WAIT_COMMAND,
                  "shell": launch.in_shell(["claude"]), "session": base.SESSION}))
"""


class UnderARoot(unittest.TestCase):
    """What shepherdr-task's modules resolve under Insiders' root, in a process of its own: everything inside the root
    (or Insiders' own temp folder), never Stable's places."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="shep-under-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.root = layout.channel_root("insiders", self.home)
        layout.write_marker(self.root, "insiders")

    def probe(self, env):
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("SHEPHERDR_", "HC_", "HERDR_", "XDG_"))}
        r = subprocess.run([sys.executable, "-c", PROBE, os.path.join(ROOT, "mods", "tasks", "bin")],
                           env={**keep, "HOME": self.home, "SHELL": "/bin/bash", **env}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        import json
        return json.loads(r.stdout)

    def test_insiders_places(self):
        env = {"SHEPHERDR_ROOT": self.root, "SHEPHERDR_SESSION": "shepherdr-insiders",
               "HERDR_APP_HOME": os.path.join(self.root, "herdr-app")}
        got = self.probe(env)
        inside = lambda p: p == self.root or p.startswith(self.root + "/")
        for k in ("app_home", "store", "worktrees"):   # (share: the code's own folder, here the checkout)
            self.assertTrue(inside(got[k]), f"{k}: {got[k]}")
        self.assertEqual(got["holds"], [os.path.join(self.root, "state", "sync-hold")])
        self.assertTrue(all(inside(t) or t.startswith("/var/tmp/shepherdr-insiders") for t in got["tmp_roots"]), got["tmp_roots"])
        self.assertIn(os.path.join(self.root, "current", "hooks", "ask-hook.sh"), got["ask"])
        # the agent's shell: Insiders' variables and commands first, after the person's profile
        line = got["shell"][2]
        self.assertIn(f"PATH={self.root}/bin:", line)
        self.assertIn("export SHEPHERDR_ROOT=" + self.root, line)
        self.assertIn("export HC_SESSION=shepherdr-insiders", line)
        self.assertLess(line.index("export PATH"), line.index('"$@"'))

    def test_stable_places_are_todays(self):
        got = self.probe({})
        self.assertEqual(got["app_home"], os.path.join(self.home, ".config", "herdr-app"))
        self.assertEqual(got["shell"][2].split(";")[0], '"$@"')
        self.assertEqual(got["ask"], 'SHEPHERDR_ASK_CHAINED=1 sh "$HOME/.local/share/shepherdr/hooks/ask-hook.sh"')
        self.assertIn(os.path.join(self.home, ".herdr", "sync-hold"), got["holds"])

    def test_an_agent_in_insiders_starts_through_its_shell_with_insiders_first(self):
        # a profile that puts ~/.local/bin first again: Insiders' commands still come first in the agent
        profile = os.path.join(self.home, ".bashrc")
        with open(profile, "w") as f:
            f.write('export PATH="$HOME/.local/bin:$PATH"\n')
        env = {"SHEPHERDR_ROOT": self.root, "SHEPHERDR_SESSION": "shepherdr-insiders"}
        argv = self.probe(env)["shell"]
        argv[-1:] = ["sh", "-c", 'echo "$PATH"']
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("SHEPHERDR_", "HC_", "HERDR_"))}
        r = subprocess.run(argv, env={**keep, "HOME": self.home}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertTrue(r.stdout.startswith(os.path.join(self.root, "bin") + ":"), r.stdout[:200])


if __name__ == "__main__":
    unittest.main()
