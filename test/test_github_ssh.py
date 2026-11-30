"""dmalis/shepherdr#376 (and #337): a repo whose remote is GitHub over SSH (`git@github.com:`), on a machine whose SSH
can't reach GitHub ("Host key verification failed": a folder copied from a Mac to a machine that never trusted GitHub's
key). shepherdr-task's own fetch, ls-remote and push (ready's) and a task's own shell go over HTTPS instead, gh signing in;
SSH that works, and every other remote, are left as they are.

Real git throughout: ssh is a fake one (GIT_SSH_COMMAND) that fails as OpenSSH does, or serves the repo locally as
GitHub's SSH would; GitHub's HTTPS is a folder of bare repos (SHEPHERDR_TASK_GITHUB_HTTPS, file://). gh never runs."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import http.server
import inspect
import os
import pty
import select
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.dont_write_bytecode = True
from shepherdr_task import base, github, launch  # noqa: E402

try:
    from shepherdr_task import github_ssh  # noqa: E402
except ImportError:  # main before the fix (the before-check runs these there)
    github_ssh = None

FAILING_SSH = """#!/bin/sh
echo "$*" >> "$SSH_LOG"
echo "Host key verification failed." >&2
exit 255
"""
# GitHub's SSH, served here: the last word is git's command (git-upload-pack 'o/r.git'), run among the bare repos.
WORKING_SSH = """#!/bin/sh
echo "$*" >> "$SSH_LOG"
for a; do last=$a; done
cd "$SSH_REPOS" && exec sh -c "$last"
"""


class SignInWanted(http.server.BaseHTTPRequestHandler):
    """GitHub's HTTPS to someone it doesn't know: every request wants a sign-in."""

    def do_GET(self):
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *args):
        pass


def sh(*args, cwd=None, env=None):
    r = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"{args}: {r.stderr}")
    return r.stdout.strip()


class GitHubOverHttps(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repos = os.path.join(self.root, "github")
        self.bare = os.path.join(self.repos, "o", "r.git")
        os.makedirs(os.path.dirname(self.bare))
        seed = os.path.join(self.root, "seed")
        sh("git", "init", "-q", "-b", "main", seed)
        sh("git", "-C", seed, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "one")
        sh("git", "clone", "-q", "--bare", seed, self.bare)
        self.main = os.path.join(self.root, "main")
        sh("git", "clone", "-q", self.bare, self.main)
        sh("git", "-C", self.main, "remote", "set-url", "origin", "git@github.com:o/r.git")
        self.log = os.path.join(self.root, "ssh.log")
        self.env = {"SSH_LOG": self.log, "SSH_REPOS": self.repos, "GIT_SSH_VARIANT": "simple",
                    "SHEPHERDR_TASK_GITHUB_HTTPS": "file://" + self.repos + "/",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t"}
        self.ssh(FAILING_SSH)
        p = mock.patch.dict(os.environ, self.env)
        p.start()
        self.addCleanup(p.stop)
        if github_ssh:
            p = mock.patch.object(github_ssh, "over_https", {})
            p.start()
            self.addCleanup(p.stop)

    def script(self, name, text):
        """A file in the scratch folder (or at a path), runnable: its path."""
        path = name if os.sep in name else os.path.join(self.root, name)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)
        return path

    def ssh(self, script):
        path = self.script("ssh", script)
        self.env["GIT_SSH_COMMAND"] = path
        os.environ["GIT_SSH_COMMAND"] = path

    def ssh_calls(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def test_herdr_tasks_fetch_goes_over_https_when_ssh_to_github_fails(self):
        ok, _, err = base.git(self.main, "fetch", "origin", "main")
        self.assertTrue(ok, err)
        self.assertTrue(base.git(self.main, "rev-parse", "--verify", "refs/remotes/origin/main")[0])
        self.assertEqual(len(self.ssh_calls()), 1)  # SSH was tried first, once

    def test_readys_push_and_ls_remote_go_over_https_and_later_ones_skip_ssh(self):
        sh("git", "-C", self.main, "checkout", "-q", "-b", "task/1")
        sh("git", "-C", self.main, "commit", "-q", "--allow-empty", "-m", "work")
        tip = sh("git", "-C", self.main, "rev-parse", "HEAD")
        ok, _, err = github.git(self.main, "push", "--quiet", "origin", "task/1")
        self.assertTrue(ok, err)
        self.assertEqual(sh("git", "--git-dir", self.bare, "rev-parse", "task/1"), tip)
        ok, out, err = github.git(self.main, "ls-remote", "origin", "refs/heads/task/1")
        self.assertTrue(ok, err)
        self.assertEqual(out.split()[:1], [tip])
        self.assertEqual(len(self.ssh_calls()), 1)  # known after the first: no SSH try for each command

    def test_a_tasks_own_shell_fetches_and_pushes_over_https(self):
        with open(os.path.join(os.environ["HOME"], ".gitconfig"), "w") as f:
            f.write("[user]\n\tname = The Person\n")
        self.addCleanup(os.remove, os.path.join(os.environ["HOME"], ".gitconfig"))
        env = launch.github_ssh.shell_env(self.main)
        self.assertEqual([e.split("=", 1)[0] for e in env], ["GIT_CONFIG_PARAMETERS"])
        shell = dict(os.environ, **dict(e.split("=", 1) for e in env))
        shell.pop("SHEPHERDR_TASK_GITHUB_HTTPS")  # the shell's git reads only its config, never shepherdr-task's
        sh("git", "fetch", "-q", cwd=self.main, env=shell)
        sh("git", "ls-remote", "origin", cwd=self.main, env=shell)
        sh("git", "commit", "-q", "--allow-empty", "-m", "by hand", cwd=self.main, env=shell)
        sh("git", "push", "-q", "origin", "HEAD:refs/heads/by-hand", cwd=self.main, env=shell)
        self.assertTrue(sh("git", "--git-dir", self.bare, "rev-parse", "by-hand"))
        self.assertEqual(sh("git", "config", "user.name", cwd=self.main, env=shell), "The Person")  # theirs, included
        self.assertIn("gh auth git-credential", sh("git", "config", "--get-all", "credential.https://github.com.helper",
                                                   cwd=self.main, env=shell))

    def test_ssh_that_works_is_kept(self):
        self.ssh(WORKING_SSH)
        ok, _, err = base.git(self.main, "fetch", "origin", "main")
        self.assertTrue(ok, err)
        self.assertIn("git-upload-pack", " ".join(self.ssh_calls()))
        self.assertEqual(launch.github_ssh.shell_env(self.main), [])

    def test_the_shell_probe_tries_ssh_once_without_a_terminal_and_works(self):
        self.ssh(WORKING_SSH)
        self.assertEqual(launch.github_ssh.shell_env(self.main), [])
        self.assertEqual(len(self.ssh_calls()), 1)

    def test_any_other_ssh_remote_is_left_alone(self):
        sh("git", "-C", self.main, "remote", "set-url", "origin", "git@git.example.com:o/r.git")
        ok, _, err = base.git(self.main, "fetch", "origin", "main")
        self.assertFalse(ok)
        self.assertIn("Host key verification failed", err)
        self.assertNotIn("HTTPS", err)
        self.assertEqual(len(self.ssh_calls()), 1)  # no second try
        self.assertEqual(launch.github_ssh.shell_env(self.main), [])
        self.assertEqual(len(self.ssh_calls()), 1)  # and no probe

    def test_an_https_remote_never_probes(self):
        sh("git", "-C", self.main, "remote", "set-url", "origin", "file://" + self.bare)
        self.assertEqual(launch.github_ssh.shell_env(self.main), [])
        self.assertEqual(self.ssh_calls(), [])

    def test_when_https_fails_too_ready_says_how_to_get_past_it(self):
        """gh can't sign git in (here: GitHub's HTTPS asks for a sign-in and gh has none)."""
        server = http.server.HTTPServer(("127.0.0.1", 0), SignInWanted)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        os.environ["SHEPHERDR_TASK_GITHUB_HTTPS"] = f"http://127.0.0.1:{server.server_port}/"
        os.environ["SHEPHERDR_TASK_GH"] = self.script("gh", "#!/bin/sh\nexit 1\n")
        ok, _, err = github.git(self.main, "push", "origin", "HEAD:refs/heads/task/1")
        self.assertFalse(ok)
        self.assertIn("Host key verification failed", err)  # git's own words kept
        self.assertIn("gh auth login", err)
        self.assertEqual(launch.github_ssh.shell_env(self.main), [])

    def test_githubs_own_refusal_over_https_is_what_ready_says(self):
        hook = os.path.join(self.bare, "hooks", "pre-receive")
        self.script(hook, "#!/bin/sh\necho 'Branch requires signed commits' >&2\nexit 1\n")
        ok, _, err = github.git(self.main, "push", "origin", "HEAD:refs/heads/task/1")
        self.assertFalse(ok)
        self.assertIn("Branch requires signed commits", err)
        self.assertNotIn("gh auth login", err)

    def test_a_push_with_several_destinations_is_never_sent_again(self):
        mirror = os.path.join(self.root, "mirror.git")
        sh("git", "init", "-q", "--bare", mirror)
        sh("git", "-C", self.main, "remote", "set-url", "--add", "--push", "origin", "file://" + mirror)
        sh("git", "-C", self.main, "remote", "set-url", "--add", "--push", "origin", "git@github.com:o/r.git")
        ok, _, err = github.git(self.main, "push", "origin", "HEAD:refs/heads/task/1")
        self.assertFalse(ok)
        self.assertIn("gh auth login", err)
        self.assertFalse(base.git(self.root, "--git-dir", self.bare, "rev-parse", "--verify", "task/1")[0])  # no HTTPS try

    def test_gh_alone_signs_in_so_its_token_never_reaches_another_helper(self):
        """A `store` helper the person set would write every credential it's told worked to ~/.git-credentials."""
        home = os.environ["HOME"]
        with open(os.path.join(home, ".gitconfig"), "w") as f:
            f.write("[credential]\n\thelper = store\n")
        self.addCleanup(os.remove, os.path.join(home, ".gitconfig"))
        os.environ["SHEPHERDR_TASK_GH"] = self.script("gh", "#!/bin/sh\necho username=x-access-token\necho password=t0k\n")
        env = dict(os.environ, GIT_CONFIG_PARAMETERS=launch.github_ssh.config_env())
        asked = "protocol=https\nhost=github.com\n\n"
        got = subprocess.run(["git", "credential", "fill"], input=asked, env=env, capture_output=True, text=True,
                             cwd=self.main)
        self.assertIn("password=t0k", got.stdout, got.stderr)
        subprocess.run(["git", "credential", "approve"], input=got.stdout + "\n", env=env, cwd=self.main, check=True,
                       capture_output=True, text=True)
        self.assertFalse(os.path.exists(os.path.join(home, ".git-credentials")))
        self.assertTrue(any(a == "credential.https://github.com.helper=" for a in launch.github_ssh.config_args()))

    def test_a_tasks_global_git_config_still_goes_to_the_persons_file(self):
        env = launch.github_ssh.shell_env(self.main)
        shell = dict(os.environ, **dict(e.split("=", 1) for e in env))
        sh("git", "config", "--global", "user.name", "Worker test", cwd=self.main, env=shell)
        self.addCleanup(os.remove, os.path.join(os.environ["HOME"], ".gitconfig"))
        launch.github_ssh.shell_env(self.main)  # another start
        self.assertEqual(sh("git", "config", "user.name", cwd=self.main, env=shell), "Worker test")

    def test_ready_never_waits_on_sshs_question_in_a_terminal(self):
        """In a terminal (an agent's pty), ssh asks "Are you sure you want to continue connecting?" on /dev/tty:
        ready's git runs with no terminal, so ssh fails at once and HTTPS takes over."""
        self.ssh("#!/bin/sh\necho \"$*\" >> \"$SSH_LOG\"\nif (exec 3</dev/tty) 2>/dev/null; then read x </dev/tty; fi\n"
                 "echo 'Host key verification failed.' >&2\nexit 255\n")
        run = self.script("run.py", "import sys\nsys.path.insert(0, sys.argv[1])\nfrom shepherdr_task import github\n"
                          "print('RESULT', github.git(sys.argv[2], 'ls-remote', 'origin')[0])\n")
        pid, fd = pty.fork()
        if pid == 0:
            os.execvpe(sys.executable, [sys.executable, run, os.path.join(ROOT, "mods", "tasks", "bin"), self.main],
                       dict(os.environ))
        seen, deadline = b"", time.time() + 20
        while b"RESULT" not in seen and time.time() < deadline:
            if select.select([fd], [], [], 0.5)[0]:
                try:
                    seen += os.read(fd, 4096)
                except OSError:
                    break
        if b"RESULT" not in seen:
            os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        self.assertIn(b"RESULT True", seen)

    def test_a_repos_own_ssh_command_is_kept_by_a_starts_fetch(self):
        """git_quick asks ssh not to prompt, but never in place of the repo's own core.sshCommand (a key for its
        account), and one repo's answer is never another's."""
        working = self.script("working-ssh", WORKING_SSH)
        sh("git", "-C", self.main, "config", "core.sshCommand", working)
        os.environ.pop("GIT_SSH_COMMAND")
        bin_dir = os.path.join(self.root, "bin")
        os.makedirs(bin_dir)
        self.script(os.path.join(bin_dir, "ssh"), FAILING_SSH)
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]
        ok, _, err = launch.git_quick(self.main, "ls-remote", "origin")
        self.assertTrue(ok, err)
        self.assertEqual(launch.github_ssh.shell_env(self.main), [])

    def test_another_remotes_answer_is_not_origins(self):
        mirror = os.path.join(self.root, "mirror.git")
        sh("git", "clone", "-q", "--bare", self.bare, mirror)
        sh("git", "-C", self.main, "remote", "add", "mirror", "file://" + mirror)
        self.assertTrue(base.git(self.main, "fetch", "mirror")[0])
        self.assertEqual([e.split("=", 1)[0] for e in launch.github_ssh.shell_env(self.main)], ["GIT_CONFIG_PARAMETERS"])

    def test_local_git_is_untouched(self):
        with mock.patch.object(github_ssh, "urls", side_effect=AssertionError("looked up remotes")):
            self.assertTrue(base.git(self.main, "status", "--porcelain")[0])

    def test_seams(self):
        """The places that use it (pinned: upstream rewrites them): shepherdr-task's one git, the network git of a start,
        and the env a task's agent starts with."""
        self.assertIn("github_ssh.network(", inspect.getsource(base.git))
        self.assertIn("github_ssh.network(", inspect.getsource(launch.git_quick))
        self.assertIn("github_ssh.shell_env(", inspect.getsource(launch.launch))


if __name__ == "__main__":
    unittest.main()
