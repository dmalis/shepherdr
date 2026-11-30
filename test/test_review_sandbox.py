"""dmalis/shepherdr#250: a Codex reviewer reads everything and writes only its task's own temp folder
(shepherdr_task/review_sandbox.py), so it can run the task's tests and still can't change the worktree.

The launch line's words and the Codex worker's allow-list run anywhere. The real check runs the same words in Codex's
own sandbox (`codex sandbox`, no agent and no sign-in), when codex is on PATH and its sandbox starts here."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)

from shepherdr_task import launch, review_sandbox, settings, task_tmp  # noqa: E402


def overrides(argv):
    """The -c overrides in a Codex command line, as {key: TOML value}."""
    out = {}
    for i, a in enumerate(argv[:-1]):
        if a == "-c":
            key, _, value = argv[i + 1].partition("=")
            out[key] = tomllib.loads(f"v = {value}")["v"]
    return out


class Roots(unittest.TestCase):
    """A scratch root standing in for task_tmp's (~/.shep-tmp, or /var/tmp/shepherdr/ on a machine of its own)."""

    base = None

    def setUp(self):
        self.root = tempfile.mkdtemp(dir=self.base)
        self.addCleanup(shutil.rmtree, self.root, True)
        p = mock.patch.object(task_tmp, "roots", lambda: [self.root])
        p.start()
        self.addCleanup(p.stop)
        self.tmp = os.path.join(self.root, "k3x9q2")
        os.mkdir(self.tmp, 0o700)
        self.wt = os.path.join(tempfile.mkdtemp(), "worktree")
        self.addCleanup(shutil.rmtree, os.path.dirname(self.wt), True)
        os.makedirs(self.wt)


class LaunchLine(Roots):
    """The reviewer's line: its task's temp folder writable, and still no write to the worktree or anything else."""

    def argv(self, tmp, *a, **k):
        return shlex.split(settings.reviewer_command("codex", *a, folder=self.wt, tmp=tmp, **k))

    def test_it_writes_only_its_task_s_temp_folder(self):
        for argv in (self.argv(self.tmp), self.argv(self.tmp, "gpt-6.2-sol", "high", fast=False, compact=300000)):
            c = overrides(argv)
            self.assertEqual(c["default_permissions"], "shepherdr-reviewer")
            # reads everything, as read-only did; writes only that folder: not the worktree, /tmp or anything else
            self.assertEqual(c["permissions.shepherdr-reviewer.filesystem"], {":root": "read", self.tmp: "write"})
            # nothing that wins over the profile, widens it, or that Codex's docs say not to combine with it
            for flag in ("--sandbox", "-s", "--add-dir", "--full-auto", "--dangerously-bypass-approvals-and-sandbox"):
                self.assertNotIn(flag, argv)
            self.assertFalse([k for k in c if k.startswith(("sandbox_mode", "sandbox_workspace_write", "sandbox_permissions"))])
            self.assertEqual(argv[argv.index("--ask-for-approval") + 1], "never")

    def test_any_other_folder_stays_read_only(self):
        # none, the machine's temp folders, the home, the worktree, a folder holding it or inside it, another name
        inside = os.path.join(self.wt, "k3x9q2")
        for tmp in (None, "", "/tmp", "/var/tmp", os.path.expanduser("~"), self.wt, os.path.dirname(self.wt), inside,
                    os.path.join(self.root, "not-ours"), os.path.join(self.root, "k3x9q2", "..", ".."), "k3x9q2"):
            argv = self.argv(tmp)
            self.assertEqual(argv[argv.index("--no-daemon") + 1:argv.index("--no-daemon") + 3], ["--sandbox", "read-only"], tmp)
            self.assertNotIn("default_permissions", " ".join(argv), tmp)
        # a temp root inside the worktree: its folder is the worktree's too
        with mock.patch.object(task_tmp, "roots", lambda: [self.wt]):
            self.assertIsNone(review_sandbox.writable(inside, self.wt))

    def test_a_task_s_brief_names_the_folder_its_start_makes(self):
        # dmalis/shepherdr#216: a folder's name is random, so the start's brief makes it (launch.brief() ->
        # task_tmp.ensure) and launch() keeps it: the reviewer's folder is the one recorded, the worker's TMPDIR
        class S:
            slug, loc, dirty = "home-dev-shop", {"folder": self.wt}, False

            def key(self, t):
                return f"{self.slug}#{t['id']}"
        t = {"id": 7, "title": "x"}
        self.assertIsNone(review_sandbox.folder_of(S(), t, self.wt))  # none yet: read-only
        with mock.patch.object(task_tmp, "root", lambda: self.root), mock.patch.object(task_tmp, "_roots",
                                                                                       lambda: [(self.root, task_tmp.NAME, True)]):
            made = task_tmp.ensure(S(), t)
            self.assertEqual(review_sandbox.folder_of(S(), t, self.wt), made)
            self.assertEqual(task_tmp.ensure(S(), t), made)  # launch() keeps it
        t["tmp"] = self.tmp  # recorded on the task: that one
        self.assertEqual(review_sandbox.folder_of(S(), t, self.wt), self.tmp)
        t["tmp"] = "/tmp"
        self.assertIsNone(review_sandbox.folder_of(S(), t, self.wt))

    def test_its_temp_folder_is_still_the_worker_s_tmpdir(self):
        # the worker's shell expands TMPDIR, TMP and TEMP as before (task_tmp.py); a different one just stays read-only
        cmd = settings.reviewer_command("codex", folder=self.wt, tmp=self.tmp)
        self.assertIn(settings.TASK_TMP, cmd)


class WorkerAllowlist(Roots):
    """A Codex worker starts its reviewer from the brief without a permission card, the old line too, and nothing wider."""

    def own(self, cmd):
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "demo#1"}):
            return launch.own_command("/x/shepherdr-task", f"hc run --bg --name demo-1-review -- {cmd} 'review'", True)

    def test_the_new_line_and_the_old_one(self):
        new = settings.reviewer_command("codex", "gpt-6.2-sol", "high", folder=self.wt, fast=False, tmp=self.tmp)
        self.assertIn("default_permissions", new)
        self.assertTrue(self.own(new))
        self.assertTrue(self.own("codex --no-daemon --sandbox read-only --ask-for-approval never --disable hooks -m gpt-6.2-sol"))

    def test_nothing_wider(self):
        line = shlex.join(["codex", "--no-daemon", *review_sandbox.args(self.tmp), "--ask-for-approval", "never"])
        self.assertTrue(self.own(line))
        for bad in ['-c \'sandbox_mode="workspace-write"\'', "-c 'default_permissions=\":workspace\"'",
                    "-c 'permissions.shepherdr-reviewer.filesystem={\":root\"=\"write\"}'",
                    "-c 'sandbox_workspace_write.writable_roots=[\"/\"]'", "--add-dir /", "--sandbox workspace-write"]:
            self.assertFalse(self.own(f"{line} {bad}"), bad)
        # the profile's own words changed in place: another folder, more of them, write everywhere, another profile
        for old, new in ((self.tmp, "/"), (self.tmp, os.path.expanduser("~")), (self.tmp, os.path.join(self.root, "nope")),
                         ('="write"}', '="write","/"="write"}'), (':root"="read"', ':root"="write"'),
                         ('default_permissions="shepherdr-reviewer"', 'default_permissions=":workspace"')):
            self.assertFalse(self.own(line.replace(old, new, 1)), new)
        # both: the read-only flag and the profile
        self.assertFalse(self.own(line.replace("--no-daemon", "--no-daemon --sandbox read-only", 1)))


def sandbox_works():
    if not shutil.which("codex"):
        return False
    try:
        r = subprocess.run(["codex", "sandbox", "-c", 'sandbox_mode="read-only"', "--", "true"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


PROBE = """import os, tempfile, unittest

class T(unittest.TestCase):
    def test_temp_file(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"ok")
        os.rmdir(tempfile.mkdtemp())

    def test_worktree_refused(self):
        with self.assertRaises(OSError):
            open(os.path.join(os.getcwd(), "written-by-reviewer"), "w")

    def test_slash_tmp_refused(self):
        with self.assertRaises(OSError):
            open("/tmp/written-by-reviewer-%d" % os.getpid(), "w")

unittest.main()
"""

PYTEST = """def test_tmp_path(tmp_path):
    (tmp_path / "a").write_text("ok")
    assert (tmp_path / "a").read_text() == "ok"
"""


@unittest.skipUnless(sandbox_works(), "codex's sandbox isn't available here")
class RealSandbox(Roots):
    """The reviewer's sandbox words in Codex's own sandbox: in a scratch worktree, a test's temp files work, writing
    the worktree is refused; read-only, the line before, has no temp folder at all."""

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", self.wt], check=True)
        with open(os.path.join(self.wt, "probe.py"), "w") as f:
            f.write(PROBE)
        with open(os.path.join(self.wt, "test_tmp_path.py"), "w") as f:
            f.write(PYTEST)

    def run_in(self, sandbox, cmd, tmp):
        env = dict(os.environ, TMPDIR=tmp, TMP=tmp, TEMP=tmp)
        return subprocess.run(["codex", "sandbox", *sandbox, "--", *cmd], cwd=self.wt, env=env, capture_output=True,
                              text=True, timeout=120)

    def reviewer(self):
        argv = shlex.split(settings.reviewer_command("codex", folder=self.wt, tmp=self.tmp))
        i = argv.index("--no-daemon")
        return argv[i + 1:argv.index("--ask-for-approval")]

    def test_temp_files_work_and_the_worktree_is_refused(self):
        r = self.run_in(self.reviewer(), [sys.executable, "probe.py"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("OK", r.stderr)
        g = self.run_in(self.reviewer(), ["git", "commit", "--allow-empty", "-q", "-m", "x"], self.tmp)
        self.assertNotEqual(g.returncode, 0)
        self.assertEqual(sorted(os.listdir(self.wt)), [".git", "probe.py", "test_tmp_path.py"])

    def test_a_tmpdir_elsewhere_stays_read_only(self):
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        r = self.run_in(self.reviewer(), [sys.executable, "probe.py"], other)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No usable temporary directory", r.stderr)

    def test_pytest_tmp_path(self):
        try:
            import pytest  # noqa: F401
        except ImportError:
            self.skipTest("no pytest here")
        r = self.run_in(self.reviewer(), [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_tmp_path.py"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 passed", r.stdout)

    def test_read_only_had_no_temp_folder(self):
        # the line before: a test's first temp file fails ("No usable temporary directory")
        r = self.run_in(["-c", 'sandbox_mode="read-only"'], [sys.executable, "probe.py"], self.tmp)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No usable temporary directory", r.stderr)


@unittest.skipUnless(sandbox_works() and os.access("/var/tmp", os.W_OK), "codex's sandbox or /var/tmp isn't available here")
class RealSandboxVarTmp(RealSandbox):
    """The same with the task temp folders under /var/tmp, where a machine of its own may keep them."""

    base = "/var/tmp"


class Loopback(Roots):
    """dmalis/shepherdr#480: a Codex reviewer's own throwaway servers on 127.0.0.1: its network on behind Codex's
    proxy with no domain allowed, only for a Codex that has the proxy, never without its temp folder's profile."""

    def argv(self, tmp, proxy):
        with mock.patch.object(settings, "codex_proxy", lambda: proxy, create=True):
            return shlex.split(settings.reviewer_command("codex", "gpt-6.2-sol", "high", folder=self.wt, tmp=tmp, fast=False))

    def test_only_with_the_proxy_and_the_profile(self):
        c = overrides(self.argv(self.tmp, True))
        self.assertIs(c["features.network_proxy"], True)
        self.assertIs(c["permissions.shepherdr-reviewer.network.enabled"], True)
        # no domain allowed, the local guard kept, no unix socket: nothing outside its own command
        self.assertFalse([k for k in c if k.startswith("permissions.shepherdr-reviewer.network.") and not k.endswith(".enabled")])
        # a Codex without the proxy: network words would leave the network open, so none
        self.assertNotIn("network", " ".join(self.argv(self.tmp, False)))
        # no temp folder: read-only as before, no network either
        self.assertNotIn("network", " ".join(self.argv(None, True)))

    def test_codex_proxy_reads_codex_s_own_feature_list(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        codex = os.path.join(d, "codex")
        # its listing with the override (the review's case: managed settings keeping it off still list it, as false)
        for listing, want in (("apply_patch_freeform  stable  true\nnetwork_proxy   experimental   true\n", True),
                              ("apply_patch_freeform  stable  true\nnetwork_proxy   experimental   false\n", False),
                              ("apply_patch_freeform  stable  true\n", False), ("", False)):
            with open(codex, "w") as f:
                f.write("#!/bin/sh\n[ \"$*\" = '-c features.network_proxy=true features list' ] && printf '%s' '" + listing + "'\n")
            os.chmod(codex, 0o755)
            os.utime(codex, (len(listing), len(listing)))  # a new mtime: the check runs again
            with mock.patch.object(settings, "cli_path", lambda n: codex), mock.patch.object(settings, "cli_dirs", lambda n: [d]):
                self.assertIs(settings.codex_proxy(), want, listing)
        with mock.patch.object(settings, "cli_path", lambda n: None):
            self.assertFalse(settings.codex_proxy())

    def own(self, cmd):
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "demo#1"}):
            return launch.own_command("/x/shepherdr-task", f"hc run --bg --name demo-1-review -- {cmd} 'review'", True)

    def test_a_codex_worker_starts_it_and_nothing_wider(self):
        with mock.patch.object(settings, "codex_proxy", lambda: True, create=True):
            line = settings.reviewer_command("codex", "gpt-6.2-sol", "high", folder=self.wt, fast=False, tmp=self.tmp)
        self.assertIn("network.enabled=true", line)
        with mock.patch.object(settings, "codex_proxy", lambda: True, create=True):
            self.assertTrue(self.own(line))
        # the review's case: a Codex whose proxy doesn't turn on here gets no network either, by the allowlist too
        with mock.patch.object(settings, "codex_proxy", lambda: False, create=True):
            self.assertFalse(self.own(line))
        self.enterContext(mock.patch.object(settings, "codex_proxy", lambda: True, create=True))
        for bad in ("-c 'permissions.shepherdr-reviewer.network.domains={\"*\"=\"allow\"}'",
                    "-c permissions.shepherdr-reviewer.network.allow_local_binding=true",
                    "-c permissions.shepherdr-reviewer.network.dangerously_allow_all_unix_sockets=true",
                    "-c features.network_proxy=false"):
            self.assertFalse(self.own(line.replace(" --ask-for-approval", f" {bad} --ask-for-approval", 1)), bad)
        # the network on without its proxy, or without the profile
        self.assertFalse(self.own(line.replace("-c features.network_proxy=true ", "", 1)))
        ro = shlex.join(["codex", "--no-daemon", "--sandbox", "read-only", *review_sandbox.LOOPBACK, "--ask-for-approval", "never"])
        self.assertFalse(self.own(ro))


def proxy_works():
    if not sandbox_works():
        return False
    from shepherdr_task import settings as s
    return getattr(s, "codex_proxy", lambda: True)()  # main has none: a before-check runs it


SERVE = """import os, socket, subprocess, sys, threading, urllib.request
from http.server import HTTPServer, SimpleHTTPRequestHandler
srv = HTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/" % srv.server_port
local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
print("own server:", local.open(url, timeout=5).status)
for name, fn in (("host server", lambda: socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=3)),
                 ("internet", lambda: socket.create_connection(("1.1.1.1", 443), timeout=3)),
                 ("internet by proxy", lambda: urllib.request.urlopen("http://example.com/", timeout=5)),
                 ("session bus", lambda: socket.socket(socket.AF_UNIX).connect("/run/user/%d/bus" % os.getuid()))):
    try:
        fn()
        print(name + ": OPEN")
    except Exception as e:
        print(name + ": blocked", type(e).__name__)
"""


@unittest.skipUnless(proxy_works(), "codex's sandbox or its network proxy isn't available here")
class RealLoopback(Roots):
    """The reviewer's words in Codex's own sandbox: a server it starts and fetches in one command answers; the internet,
    the proxy's way out, this machine's own servers and its unix sockets stay refused."""

    # RealSandbox's, without rerunning its tests
    run_in, reviewer = RealSandbox.run_in, RealSandbox.reviewer

    def test_its_own_server_and_nothing_else(self):
        with open(os.path.join(self.tmp, "serve.py"), "w") as f:
            f.write(SERVE)
        host = subprocess.Popen([sys.executable, "-u", "-m", "http.server", "0", "--bind", "127.0.0.1"], cwd=self.tmp,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(host.stdout.close)
        self.addCleanup(host.wait, 10)
        self.addCleanup(host.kill)
        port = host.stdout.readline().split("port ")[1].split()[0]
        r = self.run_in(self.reviewer(), [sys.executable, os.path.join(self.tmp, "serve.py"), port], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("own server: 200", r.stdout)
        for name in ("host server", "internet", "internet by proxy", "session bus"):
            self.assertIn(f"{name}: blocked", r.stdout)
        # the line before: no socket at all
        with mock.patch.object(settings, "codex_proxy", lambda: False, create=True):
            old = shlex.split(settings.reviewer_command("codex", folder=self.wt, tmp=self.tmp))
        words = old[old.index("--no-daemon") + 1:old.index("--ask-for-approval")]
        self.assertNotEqual(self.run_in(words, [sys.executable, os.path.join(self.tmp, "serve.py"), port], self.tmp).returncode, 0)


class ClaudeLine(Roots):
    """dmalis/shepherdr#252, #455, #457: a Claude Code reviewer runs the change's checks in Claude Code's own sandbox,
    writing only its task's temp folder, reads that folder, and a Codex worker starts it as the brief says."""

    def line(self, tmp, **k):
        return settings.reviewer_command("claude", "opus", "high", folder=self.wt, tmp=tmp, **k)

    def argv(self, tmp, **k):
        a = shlex.split(self.line(tmp, **k))
        return a[a.index("claude"):]

    def settings_of(self, argv):
        import json
        vals = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "--settings"]
        self.assertLessEqual(len(vals), 1, argv)  # one --settings: its speed and its sandbox
        return json.loads(vals[0]) if vals else {}

    def test_its_sandbox_writes_only_its_task_s_temp_folder(self):
        argv = self.argv(self.tmp, fast=False)
        box = self.settings_of(argv)["sandbox"]
        self.assertEqual(box, {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                               "filesystem": {"allowWrite": [self.tmp], "denyWrite": [os.path.realpath(self.wt)]}})
        self.assertIs(self.settings_of(argv)["fastMode"], False)  # its speed kept, in the same --settings
        self.assertIn(f"--allowedTools=Read(/{self.tmp}/**)", argv)  # the diff its worker leaves there
        self.assertIn(settings.REVIEW_TEMPLATES_READ, argv)
        # still don't-ask with the reading tools: nothing asked, no edit tool, no network domain, no unix socket
        self.assertEqual(argv[1:3], ["--permission-mode", "dontAsk"])
        self.assertIn("--tools=Read,Grep,Glob,Bash", argv)
        self.assertNotIn("network", argv[argv.index("--settings") + 1])

    def test_without_its_temp_folder_it_stays_as_before(self):
        for tmp in (None, "/tmp", self.wt, os.path.join(self.wt, "k3x9q2")):
            argv = self.argv(tmp, fast=True)
            self.assertEqual(self.settings_of(argv), {"fastMode": True}, tmp)
            self.assertEqual([a for a in argv if a.startswith("--allowedTools=")], [settings.REVIEW_TEMPLATES_READ], tmp)
        self.assertNotIn("--settings", self.argv(None))

    def own(self, cmd, cwd=None):
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "demo#1"}), mock.patch.object(os, "getcwd", lambda: cwd or self.wt):
            return launch.own_command("/x/shepherdr-task", f"hc run --bg --name demo-1-review -- {cmd} 'review'", True)

    def test_a_codex_worker_starts_it(self):
        # #328 too: the speed a Reviews pick saves, now in the same --settings as its sandbox
        for k in ({"fast": False}, {"fast": True}, {}):
            line = self.line(self.tmp, **k)
            self.assertTrue(self.own(line), line)
            self.assertTrue(self.own(line, os.path.join(self.wt, "sub")))  # started from a folder inside it
        self.assertTrue(self.own(self.line(None, fast=False)))  # the line without a temp folder

    def test_nothing_wider(self):
        import json
        line = self.line(self.tmp, fast=False)
        good = json.loads(shlex.split(line)[shlex.split(line).index("--settings") + 1])
        # started somewhere else: its own folder isn't the one the sandbox keeps read-only
        self.assertFalse(self.own(line, os.path.dirname(self.wt)))

        def with_box(**change):
            v = json.loads(json.dumps(good))
            for path, value in change.items():
                at = v
                *keys, last = path.split(".")
                for key in keys:
                    at = at[key]
                at[last] = value
            return line.replace(shlex.quote(json.dumps(good)), shlex.quote(json.dumps(v)), 1)
        for bad in (with_box(**{"sandbox.allowUnsandboxedCommands": True}), with_box(**{"sandbox.enabled": False}),
                    with_box(**{"sandbox.filesystem.allowWrite": ["/"]}), with_box(**{"sandbox.filesystem.allowWrite": [self.wt]}),
                    with_box(**{"sandbox.filesystem.denyWrite": [os.path.join(self.wt, "sub")]}),
                    with_box(**{"sandbox.filesystem.denyWrite": []}),
                    with_box(**{"sandbox.network": {"allowAllUnixSockets": True}}),
                    with_box(**{"sandbox.excludedCommands": ["*"]}), with_box(**{"permissions": {"allow": ["Bash"]}}),
                    with_box(**{"hooks": {}}), with_box(**{"fastMode": "yes"})):
            self.assertNotEqual(bad, line)
            self.assertFalse(self.own(bad), bad)
        rule = f"--allowedTools=Read(/{self.tmp}/**)"
        for other in ("--allowedTools=Read(//**)", "--allowedTools=Read(/" + os.path.expanduser("~") + "/**)",
                      f"--allowedTools=Edit(/{self.tmp}/**)", "--allowedTools=Bash", "--allowedTools=Read(//tmp/**)"):
            self.assertFalse(self.own(line.replace(shlex.quote(rule), shlex.quote(other), 1)), other)


class ReviewerWords(unittest.TestCase):
    """The reviewer's instructions say it runs the change's checks, its own servers how, and what to list instead."""

    def test_its_template(self):
        from shepherdr_task import templates
        with open(os.path.join(ROOT, "templates", "reviewer.md")) as f:
            text = f.read()
        checks = templates.REVIEWER_CHECKS_RULE.replace(templates.REVIEWER_SOCKETS_OLD, templates.REVIEWER_SOCKETS_RULE).replace(
            templates.REVIEWER_SERVER_OLD, templates.REVIEWER_SERVER_RULE)
        for words in (templates.REVIEWER_MD, text):
            self.assertIn(checks.strip(), words)
            self.assertIn("NO_PROXY=127.0.0.1,localhost", words)
            self.assertNotIn("refuses any command that isn't read-only", words)
            # the socket checks are its worker's, said before it tries one (a browser check is one of them)
            self.assertLess(words.index("refuses every unix socket"), words.index("Run the change's other checks"))
            self.assertNotIn("its own browser check", words)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(templates, "TEMPLATES", d):
            for old in (templates.REVIEWER_MD_BEFORE_CHECKS, templates.REVIEWER_MD_BEFORE_SOCKETS):
                with open(os.path.join(d, "reviewer.md"), "w") as f:
                    f.write(templates.TEMPLATE_HEADS["reviewer"] + old)
                self.assertEqual(templates.instructions("reviewer"), templates.REVIEWER_MD.strip())

    def test_its_worker_runs_the_socket_checks_first(self):
        """A reviewer's sandbox refuses unix sockets (both CLIs'): its worker runs those checks before the round and
        puts their results in its prompt; an unedited earlier worker template gets these words."""
        from shepherdr_task import templates
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            text = f.read()
        for words in (templates.WORKER_MD, text):
            self.assertIn(templates.SOCKETS_RULE, words)
        self.assertNotIn(templates.SOCKETS_RULE, templates.WORKER_MD_BEFORE_SOCKETS)
        self.assertIn(templates.WORKER_MD_BEFORE_SOCKETS, templates.OLD_WORKERS)

    def test_a_shipped_or_edited_template_gets_the_split(self):
        """The shipped templates grow past the built-in words (main's reviewer.md has its Questions line), so a
        machine whose shepherdr-task updates before its template files still gets the split from instructions(): a
        shipped template from before it, and one the person edited, get the new words and keep the rest."""
        from shepherdr_task import templates
        shipped = {}
        for role in ("worker", "reviewer"):
            with open(os.path.join(ROOT, "templates", f"{role}.md")) as f:
                text = f.read()
            shipped[role] = text[templates.FRONT.match(text).end():]
        before = {
            "worker": shipped["worker"].replace(templates.SOCKETS_RULE, templates.SOCKETS_OLD),
            "reviewer": shipped["reviewer"].replace(templates.REVIEWER_SOCKETS_RULE, templates.REVIEWER_SOCKETS_OLD).replace(
                templates.REVIEWER_SERVER_RULE, templates.REVIEWER_SERVER_OLD),
        }
        self.assertIn("Questions:", before["reviewer"])  # what the built-in lacks, so no old default matches it
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(templates, "TEMPLATES", d):
            for role in ("worker", "reviewer"):
                self.assertNotEqual(before[role], shipped[role])
                for body, want in ((before[role], shipped[role]), ("My own words.\n" + before[role], "My own words.\n" + shipped[role]),
                                   (shipped[role], shipped[role])):
                    with open(os.path.join(d, f"{role}.md"), "w") as f:
                        f.write(templates.TEMPLATE_HEADS[role] + body)
                    self.assertEqual(templates.instructions(role), want.strip(), role)


if __name__ == "__main__":
    unittest.main()
