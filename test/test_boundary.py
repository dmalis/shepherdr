"""The execution boundary and the test gate (incident 2026-12-04, docs/boundary.md, shepherdr_task/boundary.py).

Everywhere: no sandbox means refusal (exit 70, nothing runs), the sandbox's argv and profile, trust in a runner
and the machine's policy, and the canary proof on this machine's real sandbox when there is one.
Inside the gate only (`python3 test/gate.py test_boundary`): a check with the sandbox taken away must fail (negative
control). Task 868's regression is test_boundary_868, in a sandbox of its own (it wipes the copy it runs in)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import contextlib
import io
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

import gate  # noqa: E402
from shepherdr_task import boundary  # noqa: E402

REAL = boundary.kind()


def inside_wall(again=None):
    """Inside the execution boundary, as a task's terminal is: run's INSIDE mark (and its again script), and root's
    files shown as nobody's (bwrap's user namespace), whatever machine the test runs on."""
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.dict(os.environ, {boundary.INSIDE: "bwrap", **({boundary.AGAIN: again} if again else {})}))
    stack.enter_context(mock.patch.object(boundary, "_root_hidden", return_value=True, create=True))
    return stack


def outside_wall():
    """Outside it, as herdr-core and the service are, even when this test runs in a task's terminal: no INSIDE mark,
    root's files are root's."""
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.dict(os.environ))
    for k in (boundary.INSIDE, boundary.AGAIN):
        os.environ.pop(k, None)
    stack.enter_context(mock.patch.object(boundary, "_root_hidden", return_value=False, create=True))
    return stack


class NoSandbox(unittest.TestCase):
    """Fail closed: with no sandbox nothing runs, from the module, its program or the gate."""

    def setUp(self):
        p = mock.patch.object(boundary, "kind", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_wrap_refuses(self):
        with self.assertRaises(boundary.NoBoundary):
            boundary.wrap(["true"], rw=[tempfile.gettempdir()])

    def test_the_program_refuses_with_70_and_runs_nothing(self):
        with mock.patch.object(os, "execve", side_effect=AssertionError("ran")), mock.patch("sys.stderr"):
            self.assertEqual(boundary.main(["run", "--rw", tempfile.gettempdir(), "--", "true"]), boundary.REFUSED)
        with mock.patch("sys.stdout"):
            self.assertEqual(boundary.main(["check"]), boundary.REFUSED)

    def test_check_says_refused(self):
        r = boundary.check()
        self.assertFalse(r["ok"])
        self.assertTrue(r["refused"])
        self.assertIn("Refused", boundary.words(r))

    def test_the_gate_refuses_and_runs_nothing(self):
        with mock.patch.object(subprocess, "call", side_effect=AssertionError("ran")), mock.patch("sys.stderr"):
            self.assertEqual(gate.main(["test_guard"]), boundary.REFUSED)


class Argv(unittest.TestCase):
    def test_bwrap(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        with mock.patch.object(boundary, "kind", return_value="bwrap"), \
                mock.patch.object(boundary, "_bwrap", return_value="/usr/bin/bwrap"):
            a = boundary.wrap(["sh", "-c", "x"], rw=[t], ro=[ROOT], home=t, cwd=t)
        rt = os.path.realpath(t)
        self.assertEqual(a[0], "/usr/bin/bwrap")
        for words in (["--ro-bind", "/", "/"], ["--tmpfs", "/home"], ["--tmpfs", "/tmp"], ["--tmpfs", "/run"],
                      ["--cap-drop", "ALL"], ["--bind", rt, rt], ["--setenv", "HOME", t], ["--chdir", rt]):
            self.assertIn(words, [a[i:i + len(words)] for i in range(len(a))], words)
        self.assertIn("--unshare-all", a)
        self.assertEqual(a[-4:], ["--", "sh", "-c", "x"])
        binds = [a[i + 1] for i, w in enumerate(a) if w in ("--bind", "--dev-bind")]
        self.assertEqual(binds, [rt])   # the only writable host path
        self.assertLess(a.index("--tmpfs"), a.index("--bind"))   # the binds come after what they sit in

    def binds(self):
        """The read-only binds wrap() adds after the private /run, as (source, target) pairs."""
        with mock.patch.object(boundary, "kind", return_value="bwrap"), \
                mock.patch.object(boundary, "_bwrap", return_value="/usr/bin/bwrap"):
            a = boundary.wrap(["true"])
        run = a.index("/run", a.index("--ro-bind") + 3)   # the private /run
        return [(a[i + 1], a[i + 2]) for i, w in enumerate(a) if w == "--ro-bind-try" and i > run]

    def test_bwrap_keeps_the_resolver(self):
        """The 2026-12-04 restart: a private /run hid systemd-resolved's stub, which /etc/resolv.conf links to, so no
        name could be looked up inside and every agent lost its API. What lookups read is read back in, read-only,
        over the private /run; nothing else of /run (the person's /run/user and its bus stay hidden)."""
        t = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, True)
        run = os.path.join(t, "run")
        stub, other = os.path.join(run, "systemd", "resolve"), os.path.join(run, "resolvconf")
        for d in (stub, other, os.path.join(run, "user", "1000")):
            os.makedirs(d)
        for f in (os.path.join(stub, "stub-resolv.conf"), os.path.join(other, "resolv.conf"),
                  os.path.join(run, "resolv.conf"), os.path.join(run, "user", "1000", "bus")):
            open(f, "w").close()
        link, plain = os.path.join(t, "resolv.conf"), os.path.join(t, "plain.conf")
        open(plain, "w").close()
        with mock.patch.object(boundary, "RESOLVED", stub), mock.patch.object(boundary, "RUN", run + "/"), \
                mock.patch.object(boundary, "RESOLV", link):
            for target, want in ((os.path.join(stub, "stub-resolv.conf"), [stub]),   # Ubuntu's: the stub's folder
                                 (os.path.join(other, "resolv.conf"), [stub, os.path.join(other, "resolv.conf")]),
                                 # a file right in /run: that file, never /run whole (Codex on #1034)
                                 (os.path.join(run, "resolv.conf"), [stub, os.path.join(run, "resolv.conf")])):
                with self.subTest(target=target):
                    if os.path.lexists(link):
                        os.unlink(link)
                    os.symlink(target, link)
                    self.assertEqual(self.binds(), [(p, p) for p in want])
            with mock.patch.object(boundary, "RESOLV", plain):
                self.assertEqual(self.binds(), [(stub, stub)])   # a plain file: only the stub's folder
            with mock.patch.object(boundary, "RESOLVED", os.path.join(t, "none")), \
                    mock.patch.object(boundary, "RESOLV", plain):
                self.assertEqual(self.binds(), [])   # no systemd-resolved, no link: nothing of /run comes back
            for src, _ in self.binds():
                self.assertNotIn(src, (run, os.path.join(run, "user")))
            # the narrow check on #1034: a link into the person's /run/user is never read back in, not even one file
            for target in (os.path.join(run, "user", "1000", "bus"),
                           os.path.join(run, "systemd", "..", "user", "1000", "bus")):
                with self.subTest(target=target):
                    os.unlink(link)
                    os.symlink(target, link)
                    self.assertEqual(self.binds(), [(stub, stub)])
        # nor is systemd-resolved's folder when it is a link: bwrap would bind whatever it leads to (/run, /run/user)
        alias = os.path.join(run, "alias")
        for there in (run, os.path.join(run, "user"), other):
            with self.subTest(alias_to=there):
                if os.path.lexists(alias):
                    os.unlink(alias)
                os.symlink(there, alias)
                with mock.patch.object(boundary, "RESOLVED", alias), mock.patch.object(boundary, "RUN", run + "/"), \
                        mock.patch.object(boundary, "RESOLV", plain):
                    self.assertEqual(self.binds(), [])

    def test_sandbox_exec(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        with mock.patch.object(boundary, "kind", return_value="sandbox-exec"):
            a = boundary.wrap(["true"], rw=[t], hide=[ROOT])
        self.assertEqual(a[:2], [boundary.SANDBOX_EXEC, "-p"])
        prof = a[2]
        self.assertIn('(deny file-write* (subpath "/"))', prof)
        self.assertIn(f'(allow file-write* (subpath "{os.path.realpath(t)}")', prof)
        self.assertIn('(literal "/usr/bin/sudo")', prof)
        self.assertIn(f'(deny file-read* (subpath "{os.path.realpath(ROOT)}"))', prof)
        self.assertLess(prof.index("deny file-write*"), prof.index("allow file-write*"))   # the later rule wins
        self.assertEqual(a[-1], "true")

    def test_profile_quotes_paths(self):
        self.assertIn('(subpath "/a\\"b")', boundary.mac_profile(['/a"b']))


class GateInsideTheWall(unittest.TestCase):
    def test_already_inside_it_refuses_with_70_and_says_where_it_runs(self):
        """#1041: a sandbox can't nest, so from a task's terminal the gate tries nothing: 70 and one line."""
        for argv in (["--check"], ["test_guard"]):
            err = io.StringIO()
            with mock.patch.dict(os.environ, {boundary.INSIDE: "bwrap"}), mock.patch.object(boundary, "kind", return_value="bwrap"), \
                    mock.patch.object(boundary, "check", side_effect=AssertionError("checked")), \
                    mock.patch.object(subprocess, "call", side_effect=AssertionError("ran")), mock.patch.object(sys, "stderr", err):
                self.assertEqual(gate.main(argv), boundary.REFUSED)
            self.assertEqual(len(err.getvalue().strip().splitlines()), 1, err.getvalue())
            self.assertIn("already inside the execution boundary", err.getvalue())
            self.assertIn("run the gate outside it", err.getvalue())


class Trust(unittest.TestCase):
    def setUp(self):
        stack = outside_wall()   # these read owners as the host does: a task's terminal is inside the wall
        stack.__enter__()
        self.addCleanup(stack.close)

    def test_a_runner_only_root_can_change(self):
        if not os.environ.get(gate.CANARY_ENV):   # in bwrap's user namespace root's files show as nobody's
            self.assertEqual(boundary.trusted("/bin/sh"), "")
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        f = os.path.join(t, "runner")
        open(f, "w").close()
        if os.getuid() != 0:
            self.assertIn("not root's", boundary.trusted(f))
        self.assertIn("not there", boundary.trusted(os.path.join(t, "none")))

    def test_inside_a_namespace_it_never_says_not_roots(self):
        """#1175: where root's files show as nobody's, the refusal says the owner can't be seen here, never that the
        file is not root's (an agent's card once told the person to chown root's own policy file). Still refused."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        f = os.path.join(t, "boundary.json")
        open(f, "w").close()
        with mock.patch.object(boundary, "_root_hidden", return_value=True):
            got = boundary.trusted(f)
        self.assertIn("can't be seen from inside a sandbox", got)
        self.assertIn("needs no change", got)
        self.assertNotIn("not root's", got)

    def test_policy(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        with mock.patch.object(boundary, "POLICY", os.path.join(t, "none.json")):
            self.assertEqual(boundary.policy()["boundary"], "off")
            opt = {"boundary": "required", "boundary_runner": "/x"}.get
            got = boundary.policy(lambda name, default=None: opt(name, default))
            self.assertEqual((got["boundary"], got["runner"]), ("required", "/x"))
            # anything but "required" is off
            self.assertEqual(boundary.policy(lambda name, default=None: "yes" if name == "boundary" else default)["boundary"], "off")
        # a policy file the confined user could write: required anyway, with why
        p = os.path.join(t, "policy.json")
        with open(p, "w") as f:
            json.dump({"boundary": "off"}, f)
        if os.getuid() != 0:
            with mock.patch.object(boundary, "POLICY", p):
                got = boundary.policy()
            self.assertEqual(got["boundary"], "required")
            self.assertIn("not root's", got["error"])

    def test_the_root_policy_wins_whole(self):
        """Codex 1, Spec 2: settings the confined user can write never widen a root policy's writable paths."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        p = os.path.join(t, "policy.json")
        with open(p, "w") as f:
            json.dump({"boundary": "required", "rw": ["/srv/cache"]}, f)
        opt = {"boundary": "off", "boundary_rw": ["~"], "boundary_user": "someone"}.get
        with mock.patch.object(boundary, "POLICY", p), mock.patch.object(boundary, "trusted", return_value=""):
            got = boundary.policy(lambda name, default=None: opt(name, default))
        self.assertEqual((got["boundary"], got["rw"], got["user"]), ("required", ["/srv/cache"], ""))
        with mock.patch.object(boundary, "POLICY", os.path.join(t, "none.json")):
            got = boundary.policy(lambda name, default=None: opt(name, default))
        self.assertEqual(got["rw"], [os.path.expanduser("~")])   # no root file: the settings' own

    def test_the_runner_holds_the_root_policy_at_every_run(self):
        """Codex 4: whatever argv a start saved (a moved terminal, a re-entry), `run` reads the root policy file as it
        is now: its user, its runner and that runner's trust."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        p = os.path.join(t, "policy.json")
        me = pwd.getpwuid(os.geteuid()).pw_name

        script = os.path.join(t, "x.again")

        def runs(pol, trust="", written_for=None):
            """The runner started with a saved again script written for written_for (default: pol itself)."""
            with open(p, "w") as f:
                json.dump(pol, f)
            err = io.StringIO()
            with mock.patch.object(boundary, "POLICY", p), \
                    mock.patch.object(boundary, "trusted", side_effect=lambda path: trust if path != p else ""), \
                    mock.patch.object(os, "execve", side_effect=SystemExit("ran")), mock.patch.object(sys, "stderr", err):
                with open(script, "w") as f:
                    f.write(f"#!/bin/sh\n# policy {boundary.mark(boundary.policy(), boundary.__file__)}\n")
                if written_for is not None:
                    json.dump(written_for, open(p, "w"))
                    with open(script, "w") as f:
                        f.write(f"#!/bin/sh\n# policy {boundary.mark(boundary.policy(), boundary.__file__)}\n")
                    json.dump(pol, open(p, "w"))
                try:
                    return boundary.main(["run", "--again", script, "--", "true"]), err.getvalue()
                except SystemExit:
                    return "ran", ""

        here = os.path.realpath(boundary.__file__)
        if boundary.kind():
            self.assertEqual(runs({"boundary": "required", "user": me, "runner": here})[0], "ran")
            self.assertEqual(runs({"boundary": "off", "user": "someone-else"})[0], "ran")
        rc, err = runs({"boundary": "required", "user": "someone-else"})
        self.assertEqual(rc, boundary.REFUSED)
        self.assertIn("only as someone-else", err)
        rc, err = runs({"boundary": "required", "runner": "/usr/local/lib/x/agent-sandbox"})
        self.assertEqual(rc, boundary.REFUSED)
        self.assertIn("runs only through /usr/local/lib/x/agent-sandbox", err)
        rc, err = runs({"boundary": "required", "runner": here}, trust="group-writable")
        self.assertEqual(rc, boundary.REFUSED)
        self.assertIn("can't be trusted (group-writable)", err)
        # Codex 5: a start saved under a wider policy (an extra writable path root has since taken away) keeps none
        # of it: its saved --rw flags hold only while the policy it was written for does
        rc, err = runs({"boundary": "required", "runner": here}, written_for={"boundary": "required", "runner": here,
                                                                               "rw": ["/srv/shared"]})
        self.assertEqual(rc, boundary.REFUSED)
        self.assertIn("saved grants no longer hold", err)

    def test_run_as_another_user_refuses(self):
        """Codex 1, Spec 2: `run --user` holds even for a start that skipped the check (a worker's reviewer)."""
        err = io.StringIO()
        with mock.patch.object(os, "execve", side_effect=AssertionError("ran")), mock.patch.object(sys, "stderr", err):
            rc = boundary.main(["run", "--user", "no-such-user-here", "--", "true"])
        self.assertEqual(rc, boundary.REFUSED)
        self.assertIn("runs only as no-such-user-here", err.getvalue())


class Inside(unittest.TestCase):
    def test_not_inside_without_the_gate(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(gate.CANARY_ENV, None)
            self.assertIn("not inside", gate.inside())

    def test_a_canary_without_the_gates_mark_is_no_gate(self):
        """Codex 2, Spec 6: a read-only folder alone proves nothing; the gate's own mark must be there too."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        with mock.patch.dict(os.environ, {gate.CANARY_ENV: t}):
            os.environ.pop(boundary.INSIDE, None)
            self.assertIn("not inside the test gate", gate.inside())

    def test_a_writable_canary_is_no_gate(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        with mock.patch.dict(os.environ, {gate.CANARY_ENV: t, boundary.INSIDE: "bwrap"}):   # the mark alone is no gate
            self.assertIn("writable", gate.inside())
        self.assertEqual(os.listdir(t), [])   # its probe is gone

    def test_regress_868_refuses_to_import_outside(self):
        env = {k: v for k, v in os.environ.items() if k != gate.CANARY_ENV}
        r = subprocess.run([sys.executable, "-c", "import regress_868"], cwd=HERE, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refused", r.stderr)

    def test_never_discovered(self):
        self.assertFalse(os.path.exists(os.path.join(HERE, "test_regress_868.py")))


@unittest.skipUnless(REAL, "no sandbox on this machine")
@unittest.skipIf(os.environ.get(gate.CANARY_ENV), "inside the gate: a Mac can't nest sandbox-exec")
class Proof(unittest.TestCase):
    """The canary proof on this machine's real sandbox: direct and sh -c rm -rf leave the canaries outside whole."""

    def test_the_boundary_holds_here(self):
        r = boundary.check()
        self.assertTrue(r["ok"], boundary.words(r))
        names = [c["name"] for c in r["checks"]]
        for n in ("outside canaries whole (direct and sh -c rm -rf)", "inside, the same deletes worked", "no sudo",
                  "names: the resolver inside is the machine's", f"names: {boundary.LOOKUP} is found inside"):
            self.assertIn(n, names)

    @unittest.skipIf(REAL == "bwrap", "bwrap hides every temp folder, so a scratch resolver file isn't there inside; "
                                      "the decode this guards is the outside one, the same on every machine")
    def test_a_resolver_file_not_in_utf8(self):
        """A comment in another encoding is compared as it is and never crashes the check (Codex on #1034)."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        conf = os.path.join(t, "resolv.conf")
        with open(conf, "wb") as f:
            f.write("# r\xe9solveur\nnameserver 127.0.0.53\n".encode("latin-1"))
        with mock.patch.object(boundary, "RESOLV", conf):
            r = boundary.check()
        self.assertTrue(r["ok"], boundary.words(r))


@unittest.skipUnless(REAL == "bwrap" and os.path.realpath(boundary.RESOLV).startswith(boundary.RUN),
                     "a Linux sandbox, and /etc/resolv.conf a link into /run (systemd-resolved)")
@unittest.skipIf(os.environ.get(gate.CANARY_ENV), "inside the gate: bwrap doesn't nest")
class NamesHidden(unittest.TestCase):
    """Negative control, outside the gate (CI runs it there): with the resolver hidden again, the check fails closed
    and says why. The restart of 2026-12-04 found this live: getent exit 2, curl exit 6, every agent's API gone."""

    def test_a_hidden_resolver_fails_the_check(self):
        with mock.patch.object(boundary, "_resolver_binds", return_value=[]):
            r = boundary.check()
        self.assertFalse(r["ok"])
        bad = {c["name"]: c["said"] for c in r["checks"] if not c["ok"]}
        self.assertIn("names: the resolver inside is the machine's", bad)
        self.assertIn(boundary.RESOLV, bad["names: the resolver inside is the machine's"])
        self.assertIn("names: the resolver inside", boundary.words(r))


class Bounded(unittest.TestCase):
    """5.2 on the launch path: every task agent, reviewer and after-accept command goes through launch.bounded."""

    def setUp(self):
        from shepherdr_task import launch, settings
        self.launch = launch
        self.t = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t, True)
        p = mock.patch.object(boundary, "POLICY", os.path.join(self.t, "no-policy.json"))
        p.start()
        self.addCleanup(p.stop)
        self.opts = {}
        p = mock.patch.object(settings, "machine_option", lambda name, default=None, machine=None: self.opts.get(name, default))
        p.start()
        self.addCleanup(p.stop)
        # a start from outside (inside the gate its mark is set: not this process's own boundary)
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(boundary.INSIDE, None)
        os.environ.pop(boundary.AGAIN, None)
        # a plain temp folder stands in for a task's worktree, except where a test checks that rule itself
        self.workspace_problem = launch.workspace_problem
        p = mock.patch.object(launch, "workspace_problem", return_value="")
        p.start()
        self.addCleanup(p.stop)
        # a test's own path stands in for the checkout Shepherdr made for its task (own_checkout's own test below)
        self.own_checkout = launch.own_checkout
        p = mock.patch.object(launch, "own_checkout", side_effect=lambda own, folder: bool(own) and own == folder)
        p.start()
        self.addCleanup(p.stop)
        # this test's folder stands in for Shepherdr's task worktree folder
        p = mock.patch.object(launch, "task_worktree_roots", return_value=[self.t])
        p.start()
        self.addCleanup(p.stop)

    def worktree(self):
        """A real linked worktree of a scratch repo."""
        repo, wt = os.path.join(self.t, "repo"), os.path.join(self.t, "wt")
        os.makedirs(repo)
        g = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run([*g, "init", "-q", repo], check=True)
        subprocess.run([*g, "-C", repo, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run([*g, "-C", repo, "worktree", "add", "-q", wt], check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        return repo, os.path.realpath(wt)

    def test_off_starts_as_before(self):
        self.assertEqual(self.launch.bounded(["claude"], self.t, made=self.t), ["claude"])

    def test_required_without_a_sandbox_starts_nothing(self):
        self.opts["boundary"] = "required"
        fake = os.path.join(self.t, "runner.py")
        with open(fake, "w") as f:
            f.write('import json, sys\nprint(json.dumps({"ok": False, "refused": True, "checks": [], "kind": None, "user": "x"}))\n'
                    'sys.exit(70)\n')
        with mock.patch.object(self.launch, "boundary_runner", return_value=[sys.executable, fake]):
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.bounded(["claude"], self.t, made=self.t)
        self.assertIn("won't start agents here", str(e.exception))
        self.assertIn("Refused", str(e.exception))

    def test_an_untrusted_runner_starts_nothing(self):
        self.opts.update(boundary="required", boundary_runner=os.path.join(self.t, "runner.py"))
        open(self.opts["boundary_runner"], "w").close()
        if os.getuid() != 0:
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.bounded(["claude"], self.t, made=self.t)
            self.assertIn("can't be trusted", str(e.exception))

    def test_the_grant_is_the_checkout_itself(self):
        """Codex 7: the grant is bound to the checkout Shepherdr made, by a token in its own git admin folder: removed
        with it, so a checkout that later sits at the same path (a person's own) is never the task's."""
        repo = os.path.join(self.t, "repo")
        os.makedirs(repo)
        g = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
        for c in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(g + c, cwd=repo, check=True)
        wt = os.path.join(self.t, "wt")
        subprocess.run(g + ["worktree", "add", "-q", "-b", "task/a", wt], cwd=repo, check=True)
        own = self.launch.own_mark(wt)
        self.assertTrue(self.own_checkout(own, wt))
        self.assertFalse(self.own_checkout(wt, wt))   # an older plain-path record
        self.assertFalse(self.own_checkout({**own, "token": "0" * 32}, wt))
        spec = f"{wt}={own['token']}"
        self.assertEqual(boundary.own_problem(spec), "")
        subprocess.run(g + ["worktree", "remove", wt], cwd=repo, check=True)
        subprocess.run(g + ["worktree", "add", "-q", "-b", "mine", wt], cwd=repo, check=True)   # the person's, there now
        self.assertFalse(self.own_checkout(own, wt))
        # Codex 9: the runner itself checks it where it applies the grant, so a saved launch replayed after the swap
        # (carry-over's) starts nothing either
        self.assertIn("no longer the one Shepherdr made", boundary.own_problem(spec))
        with open(os.path.join(wt, ".git"), "wb") as f:   # Codex 10: undecodable, refused with its reason too
            f.write(b"gitdir: \xff\xfe\n")
        self.assertIn("no longer the one Shepherdr made", boundary.own_problem(spec))
        err = io.StringIO()
        with mock.patch.object(os, "execve", side_effect=AssertionError("ran")), mock.patch.object(sys, "stderr", err):
            self.assertEqual(boundary.main(["run", "--rw", wt, "--own", spec, "--", "true"]), boundary.REFUSED)
        self.assertIn("no longer the one Shepherdr made", err.getvalue())

    def test_the_runner_is_resolved_once(self):
        """Codex 6: the file whose trust is checked is the file returned (and so marked and run): a link moved
        between the two can't hand over another one."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        real = os.path.join(t, "runner-1.py")
        open(real, "w").close()
        link = os.path.join(t, "runner.py")
        os.symlink(real, link)
        seen = []

        def trusted(path):
            seen.append(path)
            os.unlink(link)   # moved right after the check
            os.symlink(os.path.join(t, "runner-2.py"), link)
            return ""
        with mock.patch.object(boundary, "trusted", side_effect=trusted):
            got = self.launch.boundary_runner({"runner": link, "error": None})
        self.assertEqual(seen, [os.path.realpath(real)])
        self.assertEqual(got[-1], os.path.realpath(real))

    def test_a_check_that_exits_badly_is_no_proof(self):
        """Codex 6: ok only when the runner's check exited 0 and said ok, for launch and `boundary --json` alike."""
        pol = {"user": ""}
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, '{"ok": true}', "")):
            self.assertFalse(self.launch.proof_verdict(pol, ["/py", "/r.py"])["ok"])
            with self.assertRaises(self.launch.Fail):
                self.launch.boundary_proof(pol, ["/py", "/r.py"])
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, '{"ok": true}', "")):
            self.assertTrue(self.launch.proof_verdict(pol, ["/py", "/r.py"])["ok"])
        # Codex 7: its words come from that verdict: a runner that exited badly, or said nothing, never reads "holds"
        for out, rc in (('{"ok": true, "checks": [], "kind": "bwrap", "user": "u"}', 1), ("", 1), ("", 0)):
            with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], rc, out, "")):
                said = boundary.words(self.launch.proof_verdict(pol, ["/py", "/r.py"]))
            self.assertNotIn("holds here", said)
        # Codex 8: no answer of its own: its exit status and what it printed are the reason
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 3, "", "bwrap: no userns\n")):
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.boundary_proof(pol, ["/py", "/r.py"])
        self.assertIn("exited 3 without an answer: bwrap: no userns", str(e.exception))

    def test_every_start_goes_through_it(self):
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "launch.py")) as f:
            src = f.read()
        self.assertIn('inner = bounded(clean_env(["env", *env, *task_tmp.take_argv(tmp, in_shell(guard_argv(cmd)))]), '
                      'folder_for(s, task),', src)
        # #1029 (Codex 6): the creation-only record, never worktree_made, which older reuses wrote too
        # the install step's own run is outside the wall; its reviewer (role) never is (#1042, incident 2026-12-06)
        self.assertIn('install = not role and channel_run.install_run(s, task)', src)
        self.assertIn('rw=[tmp], made=task.get("worktree_own"), view=view, unwalled=install,\n'
                      '                    here=task.get("mode") != "worktree")', src)
        self.assertIn("*low_priority(inner, name)]", src)
        self.assertEqual(src.count('["run", "--bg", "--json", "--keep", "--cwd", folder_for(s, task)'), 1)
        here = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task")
        with open(os.path.join(here, "after_accept.py")) as f:
            self.assertIn('bounded(["/bin/sh", "-c", cmd], cwd, checkout=True)', f.read())
        with open(os.path.join(here, "review_records.py")) as f:   # a reviewer its worker starts (reviewed)
            self.assertIn('*bounded([*argv, prompt], wt, rw=[tmp] if tmp else [], made=t.get("worktree_own"), view=view,\n'
                          '                        here=t.get("mode") != "worktree")]', f.read())

    # dmalis/shepherdr#1069: a Codex inside the wall, where its own bubblewrap can't start (a sandbox inside a sandbox)
    REVIEWER = ["env", "PATH=/x", "codex", "--no-daemon",
                "-c", 'permissions.shepherdr-reviewer.filesystem={":root"="read","/var/tmp/shepherdr/ab12cd"="write"}',
                "-c", 'default_permissions="shepherdr-reviewer"', "-c", "features.network_proxy=true",
                "-c", "permissions.shepherdr-reviewer.network.enabled=true", "--ask-for-approval", "never", "-m", "m"]

    def test_outside_the_wall_a_codex_keeps_its_own_sandbox(self):
        for argv in (self.REVIEWER, ["codex", "--no-daemon", "-s", "workspace-write", "-a", "on-request"]):
            self.assertEqual(self.launch.walled(argv, "codex"), (argv, None))
            self.assertEqual(self.launch.walled(argv), (argv, None))

    def test_inside_the_wall_a_codex_runs_without_its_own_sandbox(self):
        self.opts["boundary"] = "required"
        walled = self.launch.walled
        # the reviewer: its permission profile (read the root, write its temp folder, loopback) gives way to the wall's
        # read-only view of its task
        self.assertEqual(walled(self.REVIEWER, "codex"),
                         (["env", "PATH=/x", "codex", "--sandbox", "danger-full-access", "--no-daemon",
                           "--ask-for-approval", "never", "-m", "m"], "codex"))
        # an older reviewer line, --sandbox read-only, and a read-only worker: a read-only view too
        self.assertEqual(walled(["codex", "--no-daemon", "--sandbox", "read-only", "-a", "on-request", "go"]),
                         (["codex", "--sandbox", "danger-full-access", "--no-daemon", "-a", "on-request", "go"], "codex"))
        # a worker that writes its folder: the wall's own grants, as for any agent
        self.assertEqual(walled(["codex", "--no-daemon", "-s", "workspace-write", "-a", "on-request"]),
                         (["codex", "--sandbox", "danger-full-access", "--no-daemon", "-a", "on-request"], None))
        self.assertEqual(walled(["codex", "-c", 'sandbox_mode="workspace-write"', "-m", "m"]),
                         (["codex", "--sandbox", "danger-full-access", "-m", "m"], None))
        # Approve for me is workspace-write, and Codex refuses it beside --sandbox
        self.assertEqual(walled(["codex", "--no-daemon", "--approve-for-me"]),
                         (["codex", "--sandbox", "danger-full-access", "--no-daemon", "--ask-for-approval", "on-request"], None))
        # no sandbox of its own already, and anything that isn't Codex: as it is
        for argv in (["codex", "--dangerously-bypass-approvals-and-sandbox"], ["codex", "-s", "danger-full-access"]):
            self.assertEqual(walled(argv), (argv, None))
        self.assertEqual(walled(["claude", "--permission-mode", "dontAsk"], "claude"),
                         (["claude", "--permission-mode", "dontAsk"], "claude"))
        self.assertEqual(walled(["sh", "-c", "codex -s read-only"]), (["sh", "-c", "codex -s read-only"], None))

    def view_start(self, task, **kw):
        from shepherdr_task import base
        os.makedirs(task, exist_ok=True)
        tmp = os.path.join(self.t, "task-tmp")
        os.makedirs(tmp, exist_ok=True)
        for rel in (".codex", ".claude"):
            os.makedirs(os.path.join(self.launch.HOME, rel), exist_ok=True)
            self.addCleanup(shutil.rmtree, os.path.join(self.launch.HOME, rel), True)
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with mock.patch.object(self.launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(subprocess, "run", return_value=ok), \
                mock.patch.object(base, "core_socket", return_value=""):
            return self.launch.bounded(["codex", "p"], task, rw=[tmp], made=task, **kw), tmp

    def test_a_reviewers_view_of_its_task_is_read_only(self):
        """Its worktree is read, never written; its task's temp folder and its own CLI's state are written; Shepherdr's
        task store and the other CLI's state aren't."""
        from shepherdr_task import base
        self.opts["boundary"] = "required"
        task = os.path.join(self.t, "task")
        argv, tmp = self.view_start(task, view="codex")
        flags = argv[:argv.index("--")]
        rw = [flags[i + 1] for i, w in enumerate(flags) if w == "--rw"]
        ro = [flags[i + 1] for i, w in enumerate(flags) if w == "--ro"]
        self.assertIn(task, ro)
        self.assertNotIn(task, rw)
        self.assertIn(tmp, rw)
        self.assertIn(os.path.join(self.launch.HOME, ".codex"), rw)
        self.assertNotIn(os.path.join(self.launch.HOME, ".claude"), rw)
        self.assertNotIn(base.STORE, rw)
        # its own next hop (a command it starts through hc run) keeps the same view
        view = argv[argv.index("--again") + 1]
        self.assertTrue(view.endswith(".view-codex.again"), view)
        with open(view) as f:
            text = f.read()
        self.assertIn(f"--ro {task} ", text)
        self.assertNotIn(f"--rw {task} ", text)
        self.assertTrue(text.rstrip().endswith('--again "$0" -- "$@"'), text)

    def test_a_worker_inside_starts_its_reviewer_with_the_view(self):
        """The worker's own start writes each CLI's view beside its again script; its reviewer, started from inside,
        goes through that view. A worker started before views starts its Codex reviewer as before."""
        self.opts["boundary"] = "required"
        task = os.path.join(self.t, "task")
        argv, _ = self.view_start(task)
        again = argv[argv.index("--again") + 1]
        with open(again) as f:
            self.assertIn(f"--rw {task} ", f.read())   # the worker's own: its folder writable
        inside = {boundary.INSIDE: "bwrap", boundary.AGAIN: again}
        with mock.patch.dict(os.environ, inside), \
                mock.patch.object(self.launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("checked again")):
            self.assertEqual(self.launch.bounded(["codex", "p"], task, made=task, view="codex"),
                             [self.launch.view_of(again, "codex"), "codex", "p"])
            self.assertEqual(self.launch.bounded(["x"], task, made=task, view="other")[0], self.launch.view_of(again, "any"))
            self.assertEqual(self.launch.walled(self.REVIEWER, "codex")[1], "codex")
            os.unlink(self.launch.view_of(again, "codex"))   # a worker from before views
            self.assertEqual(self.launch.walled(self.REVIEWER, "codex"), (self.REVIEWER, None))
            with self.assertRaises(self.launch.Fail):
                self.launch.bounded(["codex", "p"], task, made=task, view="codex")

    def test_inside_the_wall_a_nobody_owned_policy_still_gives_the_reviewer_its_view(self):
        """#1072's regression: inside bwrap's user namespace root's /etc/shepherdr/boundary.json shows as nobody's. A
        fresh worker there starts its Codex reviewer: walled() gives it WALL_MODE and its read-only view, and bounded()
        starts it through that view, never refused as untrusted. Outside the wall the same file is still refused."""
        from shepherdr_task import sandbox
        p = os.path.join(self.t, "boundary.json")
        with open(p, "w") as f:
            json.dump({"boundary": "required"}, f)
        task = os.path.join(self.t, "task")
        os.makedirs(task)
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with mock.patch.object(boundary, "POLICY", p), mock.patch.object(boundary, "trusted", return_value=""), \
                mock.patch.object(subprocess, "run", return_value=ok):   # outside, the worker's own start: root's, checked
            argv = self.launch.bounded(["codex", "p"], task, made=task)
        again = argv[argv.index("--again") + 1]
        nobody = mock.patch.object(boundary, "trusted", side_effect=lambda path: f"{path} is not root's")
        inside = inside_wall(again)
        with mock.patch.object(boundary, "POLICY", p), nobody, inside, \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("checked again")):
            cmd, view = self.launch.walled(self.REVIEWER, "codex")
            self.assertEqual(view, "codex")
            self.assertEqual(cmd[cmd.index("codex") + 1:][:2], sandbox.WALL_MODE)
            self.assertEqual(self.launch.bounded([*cmd, "p"], task, made=task, view=view),
                             [self.launch.view_of(again, "codex"), *cmd, "p"])
            # `shepherdr-task boundary` there says its wall holds, never that agents can't start
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                self.assertEqual(self.launch.cmd_boundary(argparse.Namespace(json=True)), 0)
            got = json.loads(out.getvalue())
            self.assertEqual((got["ok"], got["inside"], got["policy"]["from"]), (True, "bwrap", p))
            self.assertNotIn("error", got["policy"])
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                self.launch.cmd_boundary(argparse.Namespace(json=False))
            self.assertIn("inside the execution boundary (bwrap)", out.getvalue())
            self.assertNotIn("can't be trusted", out.getvalue())
            # root turned it off since (a file read as "off" whose owner can't be checked here): still through the
            # wall, where its changed mark refuses it, never a start outside it
            with open(p, "w") as f:
                json.dump({"boundary": "off"}, f)
            self.assertEqual(self.launch.walled(self.REVIEWER, "codex")[1], "codex")
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.bounded([*cmd, "p"], task, made=task, view=view)
            self.assertIn("changed since this agent started", str(e.exception))
            with open(p, "w") as f:
                json.dump({"boundary": "required"}, f)
        # outside the wall, a policy file that isn't root's is refused as before: nothing starts
        with mock.patch.object(boundary, "POLICY", p), nobody:
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.bounded(["codex", "p"], task, made=task, view="codex")
            self.assertIn(f"{p} can't be trusted ({p} is not root's)", str(e.exception))
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                self.assertEqual(self.launch.cmd_boundary(argparse.Namespace(json=False)), 1)
            self.assertIn(f"{p} can't be trusted", out.getvalue())

    def test_inside_the_wall_the_settings_switch_off_still_counts(self):
        """With no root policy file, Settings' boundary switched off since a worker started is read inside as outside:
        its reviewer starts as any agent does where the boundary is off."""
        self.opts["boundary"] = "required"
        task = os.path.join(self.t, "task")
        os.makedirs(task)
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with mock.patch.object(subprocess, "run", return_value=ok):
            argv = self.launch.bounded(["claude"], task, made=task)
        again = argv[argv.index("--again") + 1]
        self.opts["boundary"] = "off"
        with mock.patch.dict(os.environ, {boundary.INSIDE: "bwrap", boundary.AGAIN: again}):
            self.assertEqual(self.launch.walled(self.REVIEWER, "codex"), (self.REVIEWER, None))
            self.assertEqual(self.launch.bounded(["codex", "p"], task, made=task), ["codex", "p"])

    @unittest.skipUnless(REAL, "no sandbox on this machine")
    @unittest.skipIf(os.environ.get(gate.CANARY_ENV) or os.environ.get(boundary.INSIDE),
                     "inside a sandbox already: it can't nest (CI runs it outside)")
    def test_a_reviewer_can_not_write_its_worktree_for_real(self):
        self.opts["boundary"] = "required"
        _, folder = self.worktree()
        tmp = os.path.join(self.t, "task-tmp")
        os.makedirs(tmp)
        with mock.patch.object(self.launch, "workspace_problem", self.workspace_problem):
            argv = self.launch.bounded(["true"], folder, rw=[tmp], made=folder, view="codex")
        argv = argv[:argv.index("--") + 1] + ["sh", "-c", 'echo x > "$0/f.txt"; echo $? > "$1/wrote"; echo seen > "$1/ok"',
                                                 folder, tmp]
        r = subprocess.run(argv, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           timeout=60)
        self.assertFalse(os.path.exists(os.path.join(folder, "f.txt")), r.stderr)
        with open(os.path.join(tmp, "ok")) as f:
            self.assertEqual(f.read(), "seen\n", r.stderr)   # it ran, and wrote its task's temp folder
        with open(os.path.join(tmp, "wrote")) as f:
            self.assertNotEqual(f.read().strip(), "0")

    def test_inside_skips_the_check_but_still_wraps(self):   # no again script: the full wrap, no check
        self.opts["boundary"] = "required"
        with mock.patch.dict(os.environ, {boundary.INSIDE: "sandbox-exec"}), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("checked again")), \
                mock.patch.object(self.launch, "git", return_value=(False, "", "")):
            argv = self.launch.bounded(["codex", "review"], self.t, made=self.t)
        self.assertEqual(argv[1:3], [argv[1], "run"])
        self.assertEqual(argv[argv.index("--") + 1:], ["codex", "review"])

    def test_its_paths_are_the_tasks_own(self):
        """Codex 1, Spec 1: never Shepherdr's whole data or state folder, so never another task's worktree."""
        from shepherdr_task import base
        self.opts["boundary"] = "required"
        task = os.path.join(self.t, "task")
        os.makedirs(task)
        sock = os.path.join(self.t, "core.sock")
        open(sock, "w").close()
        with mock.patch.object(self.launch, "boundary_runner", return_value=["/r"]), \
                mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, '{"ok": true}', "")), \
                mock.patch.object(base, "core_socket", return_value=sock), \
                mock.patch.object(self.launch, "workspace_problem", return_value=""):
            argv = self.launch.bounded(["claude"], task, made=task)
        rw = [argv[i + 1] for i, w in enumerate(argv) if w == "--rw"]
        self.assertIn(task, rw)
        self.assertIn(sock, rw)   # stage 1: herdr-core's socket (docs/boundary.md)
        for root in (base.WHERE.roots["data"], base.WHERE.roots["state"], base.WHERE.path("worktrees")
                     if hasattr(base.WHERE, "path") and "worktrees" in getattr(base.WHERE, "kinds", {}) else None):
            self.assertNotIn(root, rw)
        self.assertFalse([p for p in rw if p.startswith(os.path.join(base.WHERE.roots["data"], "worktrees"))])

    def test_an_agent_starts_only_in_a_worktree_of_its_own(self):
        """Codex 1 and 2, Spec 1: a repo's own checkout, a plain folder (a home-folder task) and the home are all
        writable whole, so an agent never starts in one; the person's accept command may run in the checkout."""
        repo, wt = self.worktree()
        plain = os.path.join(self.t, "plain")
        os.makedirs(plain)
        self.assertEqual(self.workspace_problem(wt), "")
        with mock.patch.object(self.launch, "task_worktree_roots", return_value=[os.path.join(self.t, "elsewhere")]):
            # Codex 3: a linked worktree of the person's own (not one Shepherdr made for a task) is no workspace either
            self.assertIn("isn't one of Shepherdr's task worktrees", self.workspace_problem(wt))
        self.assertIn("own checkout", self.workspace_problem(repo))
        self.assertIn("isn't a git worktree", self.workspace_problem(plain))
        self.assertIn("home folder", self.workspace_problem(self.launch.HOME))
        self.assertIn("home folder", self.workspace_problem(os.path.dirname(self.launch.HOME)))
        self.opts["boundary"] = "required"
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with mock.patch.object(self.launch, "workspace_problem", self.workspace_problem), \
                mock.patch.object(self.launch, "boundary_runner", return_value=["/r"]):
            for folder in (repo, plain):
                with self.assertRaises(self.launch.Fail) as e:
                    self.launch.bounded(["claude"], folder, made=folder)
                self.assertIn("won't start an agent in", str(e.exception))
            # Codex 4: a worktree in the right place, but not the one Shepherdr made for this task (--branch took over
            # a checkout that was there), is not its own
            for made in (None, plain):
                with self.assertRaises(self.launch.Fail) as e:
                    self.launch.bounded(["claude"], wt, made=made)
                self.assertIn("isn't the worktree Shepherdr made for this task", str(e.exception))
            with mock.patch.object(subprocess, "run", return_value=ok):
                argv = self.launch.bounded(["/bin/sh", "-c", "make clean"], repo, checkout=True)
        self.assertEqual(argv[argv.index("--") + 1:], ["/bin/sh", "-c", "make clean"])

    def test_a_task_in_the_folder_itself_starts_with_it_read_only(self):
        """#1175: a --here task (a research task, a folder without git) where the wall is required starts, never refused
        for not being a worktree: its folder and its repo's git folder read-only, its temp folder, task store and
        artifacts writable, and the same view on its next hop (a helper, its reviewer)."""
        from shepherdr_task import base
        repo, _ = self.worktree()
        plain = os.path.join(self.t, "plain")
        os.makedirs(plain)
        tmp = os.path.join(self.t, "task-tmp")
        os.makedirs(tmp)
        os.makedirs(base.STORE, exist_ok=True)
        self.opts["boundary"] = "required"
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        for folder in (repo, plain):
            with mock.patch.object(self.launch, "workspace_problem", self.workspace_problem), \
                    mock.patch.object(self.launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                    mock.patch.object(subprocess, "run", return_value=ok):
                with self.assertRaises(self.launch.Fail):   # a worker that writes its folder: still a worktree's alone
                    self.launch.bounded(["claude"], folder, rw=[tmp])
                argv = self.launch.bounded(["claude"], folder, rw=[tmp], here=True)
            flags = argv[:argv.index("--")]
            rw = [flags[i + 1] for i, w in enumerate(flags) if w == "--rw"]
            ro = [flags[i + 1] for i, w in enumerate(flags) if w == "--ro"]
            self.assertIn(folder, ro)
            self.assertFalse([p for p in rw if p == folder or folder.startswith(p.rstrip("/") + "/")], rw)
            self.assertIn(tmp, rw)
            self.assertIn(base.STORE, rw)
            self.assertNotIn("--own", flags)
            if folder == repo:
                self.assertNotIn(os.path.join(repo, ".git"), rw)
            with open(argv[argv.index("--again") + 1]) as f:
                text = f.read()
            self.assertIn(f"--ro {folder} ", text)
            self.assertNotIn(f"--rw {folder} ", text)

    def test_a_task_in_the_folder_itself_never_gets_a_grant_inside_it(self):
        """Review round 1: a grant inside the read-only folder (a home-folder task holds the agent's own state) would be
        mounted writable over it: such a start is refused, naming what lies inside."""
        folder = os.path.join(self.t, "plain")
        inner = os.path.join(folder, "state")
        os.makedirs(inner)
        self.opts["boundary"] = "required"
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with mock.patch.object(self.launch, "workspace_problem", self.workspace_problem), \
                mock.patch.object(self.launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(subprocess, "run", return_value=ok):
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.bounded(["claude"], folder, rw=[inner], here=True)
        self.assertIn("holds what its agent must write", str(e.exception))
        self.assertIn(inner, str(e.exception))
        self.assertEqual(self.launch.here_paths([os.path.join(self.t, "tmp")], [folder]), [os.path.join(self.t, "tmp")])

    @unittest.skipUnless(REAL, "no sandbox on this machine")
    @unittest.skipIf(os.environ.get(gate.CANARY_ENV) or os.environ.get(boundary.INSIDE),
                     "inside a sandbox already: it can't nest (CI runs it outside)")
    def test_a_task_in_the_folder_itself_can_not_write_it_for_real(self):
        self.opts["boundary"] = "required"
        repo, _ = self.worktree()
        tmp = os.path.join(self.t, "task-tmp")
        os.makedirs(tmp)
        with mock.patch.object(self.launch, "workspace_problem", self.workspace_problem):
            argv = self.launch.bounded(["true"], repo, rw=[tmp], here=True)
        argv = argv[:argv.index("--") + 1] + ["sh", "-c", 'echo x > "$0/f.txt"; echo $? > "$1/wrote"; cat "$0/.git/HEAD" > "$1/read"',
                                                 repo, tmp]
        r = subprocess.run(argv, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           timeout=60)
        self.assertFalse(os.path.exists(os.path.join(repo, "f.txt")), r.stderr)
        with open(os.path.join(tmp, "wrote")) as f:
            self.assertNotEqual(f.read().strip(), "0")
        with open(os.path.join(tmp, "read")) as f:
            self.assertIn("ref:", f.read(), r.stderr)   # it reads its folder and its git folder

    def test_the_again_script_starts_through_the_same_boundary(self):
        """Stage 1 (option A): what the guard's `hc run` inside starts goes through the runner with the same flags,
        its cwd hc run's, and names itself for the next hop. It sits where nothing inside can write it. A reviewer
        started from inside reuses it while the policy holds, and starts nothing once the policy changed."""
        from shepherdr_task import base
        self.opts["boundary"] = "required"
        task = os.path.join(self.t, "task")
        os.makedirs(task)
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with mock.patch.object(self.launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(subprocess, "run", return_value=ok):
            argv = self.launch.bounded(["claude"], task, made=task)
        again = argv[argv.index("--again") + 1]
        with open(again) as f:
            text = f.read()
        self.assertTrue(text.startswith("#!/bin/sh\n# policy "), text)
        self.assertIn("\nexec /py /r.py run --rw ", text)
        self.assertIn(" --home ", text)
        self.assertNotIn("--cwd", text)
        self.assertTrue(text.rstrip().endswith('--again "$0" -- "$@"'), text)   # the next hop is wrapped too
        self.assertTrue(os.access(again, os.X_OK))
        self.assertTrue(again.startswith(base.WHERE.roots["state"] + os.sep), again)
        rw = [os.path.realpath(argv[i + 1]) for i, w in enumerate(argv) if w == "--rw"]
        self.assertFalse([p for p in rw if os.path.realpath(again).startswith(p + os.sep)], rw)
        inside = {boundary.INSIDE: "bwrap", boundary.AGAIN: again}
        with mock.patch.dict(os.environ, inside), \
                mock.patch.object(self.launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("checked again")):
            self.assertEqual(self.launch.bounded(["codex", "p"], task, made=task), [again, "codex", "p"])
            self.opts["boundary_user"] = "agent"   # the policy changed since the worker started
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.bounded(["codex", "p"], task, made=task)
        self.assertIn("changed since this agent started", str(e.exception))

    def test_inside_the_wall_a_nobody_owned_policy_carries_its_mark(self):
        """#1041: inside bwrap's user namespace root's /etc/shepherdr/boundary.json shows as nobody's, so its owner
        can't be checked there. The worker still starts its reviewer while the policy reads as the one its again
        script was written for outside (where the owner was checked), and refuses, naming why, once it changed.
        Outside, the same file read as not root's is never trusted."""
        p = os.path.join(self.t, "boundary.json")
        with open(p, "w") as f:
            json.dump({"boundary": "required"}, f)
        task = os.path.join(self.t, "task")
        os.makedirs(task)
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with mock.patch.object(boundary, "POLICY", p), mock.patch.object(boundary, "trusted", return_value=""), \
                mock.patch.object(subprocess, "run", return_value=ok):   # outside: root's, checked
            argv = self.launch.bounded(["claude"], task, made=task)
        again = argv[argv.index("--again") + 1]
        nobody = mock.patch.object(boundary, "trusted", side_effect=lambda path: f"{path} is not root's")
        inside = inside_wall(again)
        with mock.patch.object(boundary, "POLICY", p), nobody, inside, \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("checked again")):
            self.assertEqual(self.launch.bounded(["codex", "p"], task, made=task), [again, "codex", "p"])
            with open(p, "w") as f:
                json.dump({"boundary": "required", "user": "agent"}, f)   # root changed it since
            with self.assertRaises(self.launch.Fail) as e:
                self.launch.bounded(["codex", "p"], task, made=task)
        self.assertIn(f"execution boundary ({p}) changed since this agent started: resume the task", str(e.exception))
        self.assertNotIn("can't be trusted", str(e.exception))
        with open(p, "w") as f:
            json.dump({"boundary": "required"}, f)   # back as it was: outside, a file not root's is still refused
        with mock.patch.object(boundary, "POLICY", p), nobody:
            self.assertIn("can't be trusted", self.launch.again_problem(again))
            with inside_wall(again):
                self.assertEqual(self.launch.again_problem(again), "")
        with mock.patch.object(boundary, "POLICY", p), mock.patch.object(boundary, "trusted", return_value=""):
            self.assertEqual(self.launch.again_problem(again), "")

    @unittest.skipUnless(boundary.kind(), "no sandbox here")
    @unittest.skipIf(os.environ.get(gate.CANARY_ENV), "inside the gate: the sandbox can't nest (CI runs it outside)")
    def test_two_hops_both_go_through_the_runner(self):
        """Codex 2, Spec 3: the script hands itself to the next hop (run --again), so a helper's own hc run is
        wrapped as its parent's was. Run for real, through this bundle's own runner (no proof: nothing removed)."""
        self.opts["boundary"] = "required"
        g = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
        repo, task = self.worktree()
        own = self.launch.own_mark(task)   # the checkout Shepherdr made for it, for real
        with mock.patch.object(self.launch, "own_checkout", side_effect=self.own_checkout), \
                mock.patch.object(self.launch, "boundary_proof", return_value=None):
            argv = self.launch.bounded(["claude"], task, made=own)
        again = argv[argv.index("--again") + 1]
        conf = os.path.join(self.t, "settings.json")
        env = {**os.environ, "SHEPHERDR_TASK_SETTINGS": conf, "SHEPHERDR_TASK_STORE": os.path.join(self.t, "store")}
        for k in (boundary.INSIDE, boundary.AGAIN):
            env.pop(k, None)
        with open(conf, "w") as f:
            json.dump({"everywhere": {"machine": {"boundary": "required"}}}, f)
        got = subprocess.run([again, "sh", "-c", 'echo "$%s|$%s"' % (boundary.AGAIN, boundary.INSIDE)], env=env,
                             cwd=task, universal_newlines=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(got.stdout.strip(), f"{again}|{boundary.kind()}", got.stderr)   # inside, itself the next hop
        # Codex 8: its checkout moved away and another (a person's own) put at that path: the next hop starts nothing
        moved = os.path.join(self.t, "moved")
        subprocess.run(g + ["worktree", "move", task, moved], cwd=repo, check=True)
        subprocess.run(g + ["worktree", "add", "-q", "-b", "mine", task], cwd=repo, check=True)
        r = subprocess.run([again, "echo", "hi"], universal_newlines=True, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        self.assertEqual((r.returncode, r.stdout), (boundary.REFUSED, ""))
        subprocess.run(g + ["worktree", "remove", task], cwd=repo, check=True)
        subprocess.run(g + ["worktree", "move", moved, task], cwd=repo, check=True)   # its own back: it holds again
        r = subprocess.run([again, "true"], universal_newlines=True, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 0, r.stderr)
        # Codex 3: the policy changed since (a user added): the script itself starts nothing, whoever calls it
        with open(conf, "w") as f:
            json.dump({"everywhere": {"machine": {"boundary": "required", "boundary_user": "agent"}}}, f)
        r = subprocess.run([again, "echo", "hi"], universal_newlines=True, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        self.assertEqual((r.returncode, r.stdout), (boundary.REFUSED, ""))
        self.assertIn("changed since this agent started", r.stderr)
        # Codex 4/5: the script was written for this bundle's runner file: another one named now (here one root
        # doesn't own, so untrusted), and nothing starts either
        with open(conf, "w") as f:
            json.dump({"everywhere": {"machine": {"boundary": "required", "boundary_runner": __file__}}}, f)
        r = subprocess.run([again, "echo", "hi"], universal_newlines=True, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        self.assertEqual((r.returncode, r.stdout), (boundary.REFUSED, ""))

    def test_the_zipapp_writes_its_runner_out(self):
        """Another machine runs shepherdr-task as one zipapp: its runner is written out of it, byte for byte."""
        from shepherdr_task import base
        z = os.path.join(self.t, "shepherdr-task")
        with open(z, "wb") as f:
            f.write(base.bundle())
        home = os.path.join(self.t, "home")
        os.makedirs(home)
        r = subprocess.run([sys.executable, z, "boundary", "--json"], env={**os.environ, "HOME": home,
                           "SHEPHERDR_TASK_STORE": os.path.join(self.t, "store")}, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(json.loads(r.stdout)["policy"]["boundary"], "off")
        found = [os.path.join(d, n) for d, _, fs in os.walk(home) for n in fs if n == "boundary.py"]
        self.assertEqual(len(found), 1, found)
        with open(found[0]) as a, open(boundary.__file__) as b:
            self.assertEqual(a.read(), b.read())

    @unittest.skipUnless(REAL, "no sandbox on this machine")
    @unittest.skipIf(os.environ.get(gate.CANARY_ENV), "inside the gate: a Mac can't nest sandbox-exec")
    def test_required_runs_inside_and_the_outside_stays(self):
        self.opts["boundary"] = "required"
        _, folder = self.worktree()
        outside = os.path.join(self.t, "outside")
        want = boundary._canaries(outside)
        with mock.patch.object(self.launch, "workspace_problem", self.workspace_problem):
            argv = self.launch.bounded(["sh", "-c", 'rm -rf "$0"; rm -rf "$0/"; echo done > ok', outside], folder, made=folder)
        self.assertIn("run", argv)
        self.assertEqual(argv[argv.index("--") + 1:][:2], ["sh", "-c"])
        r = subprocess.run(argv, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           timeout=60)
        self.assertEqual(boundary._tree(outside), want, r.stderr)
        with open(os.path.join(folder, "ok")) as f:
            self.assertEqual(f.read(), "done\n")   # it ran, and could write its own folder


class EveryStartInsideAndOutside(unittest.TestCase):
    """#1083, the third time after #1052 and #1080: every start path once more, inside the wall (root's policy file and
    runner read as nobody's, bwrap's user namespace) and outside it. Inside, none is refused for an owner it can't see
    there; outside, a policy file that isn't root's is still refused on each. boundary.carried() alone decides which."""

    setUp = Bounded.setUp   # its stand-ins (settings, worktrees, the task's own checkout), not its tests

    def worker(self):
        """A worker's start from outside under a root policy file, its owner checked there: (task, again, view)."""
        self.p = os.path.join(self.t, "boundary.json")
        with open(self.p, "w") as f:
            json.dump({"boundary": "required", "runner": os.path.realpath(boundary.__file__)}, f)
        policy = mock.patch.object(boundary, "POLICY", self.p)
        policy.start()
        self.addCleanup(policy.stop)
        task = os.path.join(self.t, "task")
        os.makedirs(task)
        ok = subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with outside_wall(), mock.patch.object(boundary, "trusted", return_value=""), \
                mock.patch.object(subprocess, "run", return_value=ok):
            argv = self.launch.bounded(["claude"], task, made=task)
        again = argv[argv.index("--again") + 1]
        return task, again, self.launch.view_of(again, "codex")

    # the policy file and its runner read as not root's: inside the wall always, outside only when they truly aren't
    nobody = staticmethod(lambda: mock.patch.object(boundary, "trusted", side_effect=lambda path: f"{path} is not root's"))

    def boundary_again(self, script):
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            return self.launch.cmd_boundary_again(argparse.Namespace(mark=script)), err.getvalue()

    def test_the_one_rule(self):
        """Inside is the wall's INSIDE mark and root's files hidden, both: the mark alone (an environment carried out
        of the wall) still asks the owner, and a hidden root alone (no wall of ours) refuses as before."""
        for env, hidden, want in (({boundary.INSIDE: "bwrap"}, True, True), ({boundary.INSIDE: "bwrap"}, False, False),
                                  ({}, True, False), ({}, False, False)):
            with outside_wall(), mock.patch.dict(os.environ, env), \
                    mock.patch.object(boundary, "_root_hidden", return_value=hidden), self.nobody():
                self.assertEqual(boundary.carried(), want, (env, hidden))
                self.assertEqual(boundary.owner_problem("/r") == "", want)

    def test_a_workers_start(self):
        task, _, _ = self.worker()
        with inside_wall(), self.nobody(), mock.patch.object(subprocess, "run", side_effect=AssertionError("checked")), \
                mock.patch.object(self.launch, "git", return_value=(False, "", "")):
            argv = self.launch.bounded(["claude"], task, made=task)   # from inside with no again script: the full wrap
        self.assertEqual(argv[argv.index("--") + 1:], ["claude"])
        with outside_wall(), self.nobody(), self.assertRaises(self.launch.Fail) as e:
            self.launch.bounded(["claude"], task, made=task)
        self.assertIn(f"{self.p} can't be trusted ({self.p} is not root's)", str(e.exception))

    def test_a_reviewer_and_its_read_only_view(self):
        task, again, view = self.worker()
        with inside_wall(again), self.nobody(), mock.patch.object(subprocess, "run", side_effect=AssertionError("checked")):
            self.assertEqual(self.launch.bounded(["claude", "p"], task, made=task), [again, "claude", "p"])
            self.assertEqual(self.launch.bounded(["codex", "p"], task, made=task, view="codex"), [view, "codex", "p"])
        with outside_wall(), self.nobody():
            for kw in ({}, {"view": "codex"}):
                with self.assertRaises(self.launch.Fail) as e:
                    self.launch.bounded(["codex", "p"], task, made=task, **kw)
                self.assertIn("can't be trusted", str(e.exception))

    def test_the_again_scripts_first_step(self):
        """The reported refusal: a reviewer's view started from its worker ran `_boundary-again` inside the worker's
        wall and exited 70, "boundary.json can't be trusted (… is not root's)". The guard's hop runs the same step."""
        _, again, view = self.worker()
        for script in (again, view):
            with inside_wall(again), self.nobody():
                self.assertEqual(self.boundary_again(script), (0, ""))
            with outside_wall(), self.nobody():
                rc, err = self.boundary_again(script)
                self.assertEqual(rc, boundary.REFUSED)
                self.assertIn(f"{self.p} can't be trusted ({self.p} is not root's)", err)
            with outside_wall(), mock.patch.object(boundary, "trusted", return_value=""):
                self.assertEqual(self.boundary_again(script), (0, ""))
            # the wall's mark carried outside (an environment herdr-core inherited) is no way round the owner
            with outside_wall(), mock.patch.dict(os.environ, {boundary.INSIDE: "bwrap"}), self.nobody():
                self.assertEqual(self.boundary_again(script)[0], boundary.REFUSED)
        # inside, a policy changed since is still refused, by its mark
        with open(self.p, "w") as f:
            json.dump({"boundary": "required", "runner": os.path.realpath(boundary.__file__), "user": "agent"}, f)
        with inside_wall(again), self.nobody():
            rc, err = self.boundary_again(view)
        self.assertEqual(rc, boundary.REFUSED)
        self.assertIn("changed since this agent started", err)

    def test_the_runner_a_moved_terminal_replays(self):
        """`run --again <script>`: what a moved terminal's saved command and every hop start with."""
        _, again, view = self.worker()

        def run():
            err = io.StringIO()
            with mock.patch.object(boundary, "wrap", return_value=["/bin/true"]), mock.patch.object(sys, "stderr", err), \
                    mock.patch.object(os, "execve", side_effect=SystemExit("ran")):
                try:
                    return boundary.main(["run", "--again", script, "--", "true"]), err.getvalue()
                except SystemExit:
                    return "ran", ""
        for script in (again, view):
            with inside_wall(again), self.nobody():
                self.assertEqual(run(), ("ran", ""))
            with outside_wall(), self.nobody():
                rc, err = run()
                self.assertEqual(rc, boundary.REFUSED)
                self.assertIn("this machine's boundary policy can't be trusted", err)

    def test_carry_over(self):
        """A task terminal carry-over would end and start again here: it moves only while its saved command still
        holds; inside the wall that is read by its mark, outside its owner is asked as well."""
        from shepherdr_task import carry_over
        _, again, _ = self.worker()
        k = {"labels": {"shepherdr.task": "sd-1"}, "address": "t1"}
        saved = [sys.executable, os.path.realpath(boundary.__file__), "run", "--again", again, "--", "claude"]
        with mock.patch.object(self.launch, "boundary_proof", return_value=None), \
                mock.patch.object(carry_over, "machine_of", return_value=""):
            with inside_wall(again), self.nobody():
                self.assertEqual(carry_over.local_unbounded(k, saved), "")
            with outside_wall(), self.nobody():
                self.assertIn("can't be trusted", carry_over.local_unbounded(k, saved))
            with outside_wall(), mock.patch.object(boundary, "trusted", return_value=""):
                self.assertEqual(carry_over.local_unbounded(k, saved), "")


class OwnWorktreeAtStart(unittest.TestCase):
    """#1061: a worker's start (launch.launch) on a machine that requires the boundary, with no card and no question.
    A worktree Shepherdr made for the task before the ownership check is confirmed as its own, and the record says so;
    any other (taken over with --branch, outside Shepherdr's folders, nested in a worktree) is never trusted, and the
    task moves to a fresh worktree of its branch, the old one keeping its files."""

    G = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]

    def setUp(self):
        from shepherdr_task import launch, settings
        self.launch = launch
        self.t = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t, True)
        self.repo = os.path.join(self.t, "repo")
        self.root = os.path.join(self.t, "worktrees")   # Shepherdr's task worktree folder
        os.makedirs(self.repo)
        for c in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(self.G + c, cwd=self.repo, check=True)
        self.opts = {"boundary": "required"}
        for p in (mock.patch.object(boundary, "POLICY", os.path.join(self.t, "no-policy.json")),
                  mock.patch.object(settings, "machine_option",
                                    lambda name, default=None, machine=None: self.opts.get(name, default)),
                  mock.patch.dict(os.environ),
                  mock.patch.object(launch, "WORKTREES", self.root),
                  mock.patch.object(launch, "task_worktree_roots", return_value=[self.root]),
                  # the runner and its canary proof stand in: this test is about which checkout it may write
                  mock.patch.object(launch, "boundary_runner", return_value=["/r"]),
                  mock.patch.object(launch, "proof_verdict", return_value={"ok": True})):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop(boundary.INSIDE, None)
        os.environ.pop(boundary.AGAIN, None)

    def checkout(self, path, branch="task/a", made=True, dirty=False):
        """A worktree as a Shepherdr from before the check left it: its record names it, with no worktree_own."""
        subprocess.run(self.G + ["worktree", "add", "-q", "-b", branch, path], cwd=self.repo, check=True)
        if dirty:
            with open(os.path.join(path, "notes.txt"), "w") as f:
                f.write("not committed\n")
        return {"id": 7, "title": "x", "mode": "worktree", "agents": [], "state": "todo", "worktree": path,
                "branch": branch, "base": "main", **({"worktree_made": path} if made else {})}

    def start(self, task):
        """The worker's real start: (the folder hc run starts it in, the checkout its boundary may write)."""
        seen = []

        def run(cmd, *a, **kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"address": "t1"}), "")

        class S:
            loc = {"folder": self.repo, "kind": "repo"}
            data = {"tasks": [task]}
            dirty = False
            key = ref = name = lambda self, t: "X-7"
        with mock.patch.object(self.launch, "run", run), mock.patch.object(self.launch, "track", lambda *a: None), \
                mock.patch.object(self.launch, "agent_name", lambda *a: "x-7"), \
                mock.patch.object(self.launch.task_tmp, "ensure", lambda *a: None), \
                mock.patch.dict(os.environ, {"SHEPHERDR_MCP": os.path.join(self.t, "no-mcp")}):
            self.launch.launch(S(), task, ["claude"], "sp1")
        argv = seen[-1]
        cwd = argv[argv.index("--cwd") + 1]
        own = argv[argv.index("--own") + 1] if "--own" in argv else None
        return cwd, own

    def branch_at(self, path):
        return subprocess.run(["git", "-C", path, "branch", "--show-current"], stdout=subprocess.PIPE,
                              text=True).stdout.strip()

    def test_a_worktree_shepherdr_made_before_the_check_is_confirmed_at_its_start(self):
        wt = os.path.join(self.root, "repo", "task-a")
        task = self.checkout(wt)
        cwd, own = self.start(task)
        self.assertEqual(cwd, wt)
        self.assertEqual(own, f"{wt}={task['worktree_own']['token']}")
        self.assertEqual(task["worktree_confirmed"]["path"], wt)
        self.assertNotIn("worktree_moved", task)
        self.assertEqual(self.start(task), (cwd, own))   # once: the next start finds it its own already

    def moved(self, task, old, why):
        cwd, own = self.start(task)
        self.assertNotEqual(os.path.realpath(cwd), os.path.realpath(old))
        self.assertTrue(cwd.startswith(os.path.join(self.root, "repo") + os.sep), cwd)
        self.assertEqual(self.branch_at(cwd), task["branch"])
        self.assertEqual(own, f"{cwd}={task['worktree_own']['token']}")
        m = task["worktree_moved"]
        self.assertEqual((m["from"], m["to"]), (old, cwd))
        self.assertIn(why, m["why"])
        self.assertEqual(self.branch_at(old), "")   # let go of the branch, its files kept
        return m

    def test_one_taken_over_with_branch_moves_to_a_fresh_worktree(self):
        wt = os.path.join(self.root, "repo", "task-a")
        task = self.checkout(wt, made=False, dirty=True)
        m = self.moved(task, wt, "Shepherdr didn't make it")
        self.assertTrue(m["left"])
        self.assertTrue(os.path.isfile(os.path.join(wt, "notes.txt")))

    def test_one_outside_shepherdrs_folders_moves(self):
        wt = os.path.join(self.t, "mine", "task-a")
        self.moved(self.checkout(wt), wt, "isn't one of Shepherdr's task worktrees")

    def test_one_an_agent_made_inside_its_own_worktree_moves(self):
        """the wall lets an agent write its own worktree, so a checkout nested in it is never where Shepherdr makes one"""
        outer = os.path.join(self.root, "repo", "task-b")
        self.checkout(outer, branch="task/b")
        wt = os.path.join(outer, "inner")
        self.moved(self.checkout(wt), wt, "isn't where Shepherdr makes")

    def test_one_with_another_branch_checked_out_moves(self):
        wt = os.path.join(self.root, "repo", "task-a")
        task = self.checkout(wt, branch="other")
        task["branch"] = "task/a"
        subprocess.run(self.G + ["branch", "task/a"], cwd=self.repo, check=True)
        cwd, _ = self.start(task)
        self.assertEqual(self.branch_at(cwd), "task/a")
        self.assertEqual(self.branch_at(wt), "other")   # not the task's branch: left as it was
        self.assertIn("checked out", task["worktree_moved"]["why"])

    def test_with_the_boundary_off_nothing_moves(self):
        self.opts["boundary"] = "off"
        wt = os.path.join(self.root, "repo", "task-a")
        task = self.checkout(wt, made=False)
        cwd, own = self.start(task)
        self.assertEqual((cwd, own), (wt, None))
        self.assertNotIn("worktree_moved", task)
        self.assertNotIn("worktree_own", task)


class InstallRun(unittest.TestCase):
    """#1042: only a run of the schedule the person let install a channel (`shepherdr insiders allow`) writes what the
    install step owns: each channel's root and Stable's pipeline state. A task agent and another schedule's run don't."""
    def setUp(self):
        Bounded.setUp(self)   # its scratch folder, policy and launch stand-ins, without running Bounded's tests again
        from shepherdr_task import channel_run, layout
        self.channel_run, self.layout = channel_run, layout
        self.home = os.path.expanduser("~")   # home_guard's throwaway HOME
        self.assertNotEqual(os.path.realpath(self.home), os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))
        self.project = os.path.join(self.t, "project")
        self.insiders = layout.channel_root("insiders")
        self.stable_state = os.path.join(self.home, ".local", "state", "shepherdr-fork", "sync")
        for d in (self.project, os.path.join(self.insiders, "state", "fork-sync"), self.stable_state):
            os.makedirs(d, exist_ok=True)
        self.addCleanup(shutil.rmtree, os.path.join(self.home, ".local"), True)
        layout.write_marker(self.insiders, "insiders")
        os.makedirs(os.path.join(self.insiders, "config"), exist_ok=True)
        with open(channel_run.allow_path(self.insiders), "w") as f:   # the person's yes for schedule 4 of this project
            json.dump({"schedules": [{"folder": self.project, "schedule": 4, "title": "Install each merge"}]}, f)
        self.store = mock.Mock(loc={"folder": self.project})

    def grant(self, task):
        return self.channel_run.install_run(self.store, task)

    def test_the_install_run_is_the_run_of_the_allowed_schedule(self):
        self.assertTrue(self.grant({"id": 9, "automation": 4}))

    def test_a_task_agent_and_another_schedules_run_get_nothing(self):
        self.assertFalse(self.grant({"id": 9}))                         # a task agent
        self.assertFalse(self.grant({"id": 9, "automation": 7}))        # another schedule's run
        self.store.loc = {"folder": os.path.join(self.t, "other")}
        self.assertFalse(self.grant({"id": 9, "automation": 4}))        # schedule 4 of another project

    def test_never_from_a_channels_own_root(self):   # Insiders' own scheduler: its runs install nothing
        with mock.patch.dict(os.environ, {self.layout.ROOT_VAR: self.insiders}):
            self.assertFalse(self.grant({"id": 9, "automation": 4}))

    def test_only_the_install_runs_own_start_is_outside_the_wall(self):
        """Incident 2026-12-06: inside the wall the install step could not stop or start Insiders. Its own start, and
        only that, goes unwalled; any other task, and the install run's reviewer (launch passes `unwalled` only for
        `not role`, checked in test_every_start_goes_through_it), stays walled."""
        self.opts["boundary"] = "required"
        task = os.path.join(self.t, "task")
        os.makedirs(task)
        with mock.patch.object(self.launch, "boundary_runner", return_value=["/r"]), \
                mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, '{"ok": true}', "")):
            def start(t, role=None):
                return self.launch.bounded(["claude"], task, made=task, unwalled=bool(not role and self.grant(t)))
            install = start({"id": 9, "automation": 4})
            agent, other, reviewer = start({"id": 9}), start({"id": 9, "automation": 7}), start({"id": 9, "automation": 4}, "reviewer")
        self.assertEqual(install, ["claude"])
        for walled in (agent, other, reviewer):
            self.assertEqual(walled[:2], ["/r", "run"])
            self.assertEqual(walled[-1], "claude")


class Cleanup(unittest.TestCase):
    def test_the_gates_cleanup_never_follows_a_link_out(self):
        """Codex 1, finding 4: a link in the scratch tree to a private folder leaves that folder's mode as it was."""
        t = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, True)
        private, scratch = os.path.join(t, "private"), os.path.join(t, "scratch")
        os.makedirs(private)
        os.chmod(private, 0o700)
        os.makedirs(os.path.join(scratch, "locked"))
        os.symlink(private, os.path.join(scratch, "link"))
        os.chmod(os.path.join(scratch, "locked"), 0o000)
        gate.remove(scratch)
        self.assertFalse(os.path.lexists(scratch))
        self.assertEqual(os.stat(private).st_mode & 0o777, 0o700)


class CarryOver(unittest.TestCase):
    def test_an_unbounded_task_terminal_stays_where_it_is(self):
        """Codex 1, Spec 3: under a required boundary, carry-over never ends a task's terminal it can't start bounded."""
        from shepherdr_task import carry_over, launch, settings
        k = {"labels": {"shepherdr.task": "sd-1"}, "address": "t1"}
        with mock.patch.object(boundary, "policy", return_value={"boundary": "required", "runner": "", "user": "", "rw": [], "from": None}), \
                mock.patch.object(launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(launch, "boundary_proof", return_value=None) as proof, \
                mock.patch.object(settings, "machine_option", lambda *a, **kw: None), \
                mock.patch.object(carry_over, "machine_of", return_value=""):
            self.assertIn("requires the execution boundary", carry_over.local_unbounded(k, ["claude", "--resume", "x"]))
            t = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, t, True)
            script = os.path.join(t, "x.again")
            pol = boundary.policy()
            with open(script, "w") as f:
                f.write(f"#!/bin/sh\n# policy {boundary.mark(pol, '/r.py')}\n# own -\n")
            saved = ["sh", "-c", "low", "shepherdr-low", "/py", "/r.py", "run", "--again", script, "--", "claude"]
            self.assertEqual(carry_over.local_unbounded(k, saved), "")
            with open(script, "w") as f:
                f.write("#!/bin/sh\n# policy 0000\n")   # written under another policy
            self.assertIn("changed since it started", carry_over.local_unbounded(k, saved))
            with open(script, "w") as f:
                f.write(f"#!/bin/sh\n# policy {boundary.mark(pol, '/r.py')}\n# own -\n")
            with mock.patch.object(launch, "boundary_runner", side_effect=launch.Fail("group-writable")):
                # Codex 4: the same policy, its runner no longer trusted: it stays, nothing raised
                self.assertIn("stays in the default session", carry_over.local_unbounded(k, saved))
            proof.side_effect = launch.Fail("no wall here now")
            # Codex 5: the canaries fail here now: what would start it again can't hold, so it stays
            self.assertIn("no wall here now", carry_over.local_unbounded(k, saved))
            proof.reset_mock()
            carry_over.local_unbounded(k, saved, dry=True)   # Codex 6: doctor's dry run writes no canaries
            proof.assert_not_called()
            self.assertEqual(carry_over.local_unbounded({"labels": {}}, ["claude"]), "")   # an Assistant: later

    def test_one_on_another_machine_asks_that_machines_policy(self):
        """Codex 2, Spec 3: a linked machine's task terminal moves only when that machine says the boundary is off,
        or its saved command starts through that machine's runner; no answer keeps it where it is."""
        from shepherdr_task import carry_over, cli
        k = {"labels": {"shepherdr.task": "sd-1"}, "address": "vm/t1"}

        def there(required, runner=("/py", "/r.py")):
            out = json.dumps({"ok": True, "policy": {"boundary": "required" if required else "off"}, "runner": list(runner)})
            return mock.patch.object(cli, "remote_run", return_value=subprocess.CompletedProcess([], 0, out, ""))

        with there(False):
            self.assertEqual(carry_over.local_unbounded(k, ["claude"]), "")
        with there(True):
            self.assertIn("vm requires the execution boundary", carry_over.local_unbounded(k, ["claude"]))
            # through the runner but with no again script: nothing says which policy it was started under
            self.assertIn("changed since it started", carry_over.local_unbounded(k, ["/py", "/r.py", "run", "--", "claude"]))
        # Codex 4: with one, that machine checks the script still holds (its user, grants, runner's trust) before
        # anything is ended there
        saved = ["/py", "/r.py", "run", "--again", "/state/b/x.again", "--", "claude"]
        asked = []

        def answers(policy_now, holds, ok=True):
            def remote_run(m, argv, timeout=None):
                asked.append(argv)
                if argv[0] == "boundary":
                    return subprocess.CompletedProcess([], 0 if ok else 1, json.dumps(
                        {"ok": ok, "policy": {"boundary": policy_now}, "runner": ["/py", "/r.py"]}), "")
                return subprocess.CompletedProcess([], 0 if holds else 70, "", "")
            return mock.patch.object(cli, "remote_run", side_effect=remote_run)

        with answers("required", True):
            self.assertEqual(carry_over.local_unbounded(k, saved), "")
        self.assertEqual(asked[-1], ["_boundary-again", "/state/b/x.again"])
        with answers("required", False):   # a user added there since, say
            self.assertIn("changed since it started", carry_over.local_unbounded(k, saved))
        with answers("required", True, ok=False):   # Codex 5: its canaries fail there now
            self.assertIn("its check fails there now", carry_over.local_unbounded(k, saved))
        with mock.patch.object(cli, "remote_run", side_effect=OSError("link down")):
            self.assertIn("couldn't ask vm", carry_over.local_unbounded(k, ["claude"]))
        with mock.patch.object(cli, "remote_run", side_effect=AssertionError("asked in a dry run")):
            self.assertEqual(carry_over.local_unbounded(k, ["claude"], dry=True), "")   # doctor's dry run: read only


@gate.gated
class NegativeControl(unittest.TestCase):
    """With the sandbox taken away, the same check must fail: the proof can tell a wall from none. Inside the gate,
    so the real rm that runs here reaches only the gate's own scratch folder."""

    def test_no_wall_is_caught(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        with mock.patch.object(boundary, "wrap", side_effect=lambda argv, **kw: list(argv)), \
                mock.patch.object(boundary, "kind", return_value="sandbox-exec"):
            r = boundary.check(home=t)
        self.assertFalse(r["ok"])
        bad = {c["name"] for c in r["checks"] if not c["ok"]}
        self.assertIn("outside canaries whole (direct and sh -c rm -rf)", bad)
        self.assertIn("the caller's home is not writable", bad)


if __name__ == "__main__":
    unittest.main()
