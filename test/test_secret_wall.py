"""shepherdr-secret inside the execution boundary (docs/boundary.md, "Secrets inside the wall").

Inside the wall a process has a pid namespace of its own, so the terminal it runs in can't be matched to its ancestors
there. The command routes itself through a request label and pipes, and the main machine's `serve` (outside) answers only
into a pipe that one of the terminal's own processes holds open. These tests run the real command, as a subprocess, with
a recording `hc`, a vault of their own and a thread standing in for Shepherdr's service (it runs `serve` when a
terminal gets a request label, outside the "wall"):
- list, run and ask work for a process of the terminal, and a run's output masks the value;
- set keeps a value from stdin at the agent's own reach only (its space, its machine, Everywhere), never at another's;
- a process that isn't the terminal's, naming it, gets nothing and nothing is written;
- no value passes an argument, a label or the recorder's log.
One class also does it for real, in bubblewrap's own pid namespace, where bwrap can run here (skipped where it can't)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
SECRET = os.path.join(ROOT, "bin", "shepherdr-secret")
TERMINAL, SPACE, OTHER = "t7", "spMine", "spOther"
TOKEN = "cf-token-8f3a91c27b64d05e"

# The recorder: `hc get T --json`, `hc label T k=v` (empty: removes it), `hc ls --json`; every call is logged.
FAKE_HC = f"""#!{sys.executable}
import json, os, sys
d = os.environ["FAKE_HC_STATE"]
a = sys.argv[1:]
with open(os.path.join(d, "log.jsonl"), "a") as f:
    f.write(json.dumps(a) + "\\n")
path = os.path.join(d, "terminals.json")
terms = json.load(open(path))
if a[:1] == ["get"]:
    t = terms.get(a[1])
    print(json.dumps(t if t else {{"error": "no such terminal"}}))
elif a[:1] == ["label"]:
    k, _, v = a[2].partition("=")
    labels = terms[a[1]]["labels"]
    if v:
        labels[k] = v
    else:
        labels.pop(k, None)
    json.dump(terms, open(path + ".tmp", "w"))
    os.replace(path + ".tmp", path)
elif a[:1] == ["ls"]:
    print(json.dumps({{"terminals": [{{"address": k, "state": "live", "name": k}} for k in terms]}}))
else:
    print("null")
"""


def bwrap_works():
    b = next((p for p in ("/usr/bin/bwrap", "/usr/local/bin/bwrap") if os.path.exists(p)), None)
    if not b:
        return False
    try:
        return subprocess.run([b, "--unshare-all", "--ro-bind", "/", "/", "--proc", "/proc", "true"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class Wall(unittest.TestCase):
    """A machine of its own: vault, hc recorder, and a terminal t7 (space spMine) whose process is `self.root`."""

    def setUp(self):
        # self.dir is what the wall may change (the recorder's state, its own pipes); the keeper's vault and core are apart
        self.dir = tempfile.mkdtemp(prefix="shep-secret-wall-")
        self.keeper = tempfile.mkdtemp(prefix="shep-secret-keeper-")
        self.state = os.path.join(self.dir, "hc")
        self.bin = os.path.join(self.dir, "bin")
        self.vault = os.path.join(self.keeper, "vault.json")
        for d in (self.state, self.bin, os.path.join(self.keeper, "core")):
            os.makedirs(d)
        with open(os.path.join(self.bin, "hc"), "w") as f:
            f.write(FAKE_HC)
        os.chmod(os.path.join(self.bin, "hc"), 0o755)
        self.keep([("CLOUDFLARE_API_TOKEN", "space", SPACE, "mine-space-value"), ("OTHER_SPACE_KEY", "space", OTHER, "other-space-value"),
                   ("GH_TOKEN", "everywhere", None, "everywhere-value")])
        self.env = {**os.environ, "HOME": self.dir, "SHEPHERDR_HOME": self.dir, "SHEPHERDR_SECRET_VAULT": self.vault,
                    "SHEPHERDR_SECRET_CORE": os.path.join(self.keeper, "core"), "SHEPHERDR_SESSION": "wall-test",
                    "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""), "FAKE_HC_STATE": self.state,
                    "SHEPHERDR_SECRET_WAIT": "6", "TMPDIR": self.dir}
        for k in ("HC_SESSION", "SHEPHERDR_BOUNDARY"):   # the test may itself run inside a wall
            self.env.pop(k, None)
        self.env.pop("HC_TERMINAL_SOCKET", None)
        self.roots = []
        self.servers = []
        self.stop = threading.Event()
        self.served = set()
        self.service = threading.Thread(target=self.watch, daemon=True)
        self.service.start()

    def tearDown(self):
        self.stop.set()
        self.service.join(5)
        for p in self.roots:
            p.kill()
            p.wait()
            for f in (p.stdin, p.stdout, p.stderr):
                if f:
                    f.close()
        for p in self.servers:
            p.kill()
            p.wait()
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(self.keeper, ignore_errors=True)

    def keep(self, rows):
        with open(self.vault, "w") as f:
            json.dump({"version": 1, "secrets": [{"name": n, "scope": sc, "machine": None, "space": sp, "value": v} for n, sc, sp, v in rows]}, f)
        os.chmod(self.vault, 0o600)

    def vault_rows(self):
        with open(self.vault) as f:
            return {(e["name"], e["scope"], e["space"]): e["value"] for e in json.load(f)["secrets"]}

    def terminal(self, pid, labels=None):
        with open(os.path.join(self.state, "terminals.json"), "w") as f:
            json.dump({TERMINAL: {"address": TERMINAL, "state": "live", "pid": pid, "foreground": {"pid": pid}, "parent": None,
                                  "labels": {"shepherdr.task.space": SPACE, **(labels or {})}}}, f)

    def watch(self):
        """Shepherdr's service, outside the wall: it runs `serve` once for each request label it sees."""
        env = {k: v for k, v in self.env.items() if k != "SHEPHERDR_BOUNDARY"}
        while not self.stop.is_set():
            try:
                with open(os.path.join(self.state, "terminals.json")) as f:
                    terms = json.load(f)
            except (OSError, ValueError):
                terms = {}
            for tid, t in terms.items():
                w = t["labels"].get("shepherdr.secret.want")
                if w and w not in self.served:
                    self.served.add(w)
                    self.servers.append(subprocess.Popen([sys.executable, SECRET, "serve", tid], env=env, stdin=subprocess.DEVNULL,
                                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            time.sleep(0.05)

    def inside(self, args, stdin=None, wall=True, member=True):
        """Runs shepherdr-secret as a process of terminal t7 (member), or as one that isn't, naming it. wall: with the mark
        the boundary's runner sets (a string: that mark, "sandbox-exec" on a Mac). Returns (exit code, stdout, stderr)."""
        env = {**self.env, "HC_TERMINAL_ID": TERMINAL, **({"SHEPHERDR_BOUNDARY": "bwrap" if wall is True else wall} if wall else {})}
        cmd = [sys.executable, SECRET, *args]
        if member:
            # the terminal's own process: the client is its child (the root waits for its pid to be recorded first)
            root = subprocess.Popen(["sh", "-c", 'read go; "$@"; echo "rc=$?" >&2', "sh", *cmd], env=env, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.roots.append(root)
            self.terminal(root.pid, self.labels)
            out, err = root.communicate(b"go\n" + (stdin or b""), timeout=60)
            err = err.decode()
            code = int(err.rsplit("rc=", 1)[1].strip())
            return code, out.decode(), err.rsplit("rc=", 1)[0]
        # not the terminal's: its processes are a sleeping one the test keeps, this one is no relation
        idle = subprocess.Popen(["sleep", "300"])
        self.roots.append(idle)
        self.terminal(idle.pid, self.labels)
        p = subprocess.run(cmd, env=env, input=stdin or b"", capture_output=True, timeout=60)
        return p.returncode, p.stdout.decode(), p.stderr.decode()

    labels = None

    def asked(self):
        with open(os.path.join(self.state, "log.jsonl")) as f:
            return [json.loads(l) for l in f]

    def labels_now(self):
        with open(os.path.join(self.state, "terminals.json")) as f:
            return json.load(f)[TERMINAL]["labels"]


class Inside(Wall):
    def test_list_shows_what_the_agents_own_reach_has_and_no_other_space(self):
        code, out, err = self.inside(["list"])
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(out.splitlines()), ["CLOUDFLARE_API_TOKEN (this space)", "GH_TOKEN (Everywhere)"])

    def test_run_gives_the_command_the_value_and_masks_it_in_the_output(self):
        code, out, err = self.inside(["run", "CLOUDFLARE_API_TOKEN", "--", "sh", "-c", 'echo "token=$CLOUDFLARE_API_TOKEN"; echo "n=${#CLOUDFLARE_API_TOKEN}"'])
        self.assertEqual(code, 0, err)
        self.assertIn("token=[CLOUDFLARE_API_TOKEN hidden]", out)
        self.assertIn("n=16", out)   # the command had the whole value
        self.assertNotIn("mine-space-value", out + err)

    def test_a_name_kept_only_for_another_space_isnt_there(self):
        code, out, err = self.inside(["run", "OTHER_SPACE_KEY", "--", "true"])
        self.assertEqual(code, 1)
        self.assertIn("No secret OTHER_SPACE_KEY for this agent", err)
        self.assertNotIn("other-space-value", out + err)

    def test_a_reviewer_gets_nothing(self):
        self.labels = {"shepherdr.role": "reviewer"}
        code, out, err = self.inside(["list"])
        self.assertEqual(code, 1)
        self.assertIn("Reviewers can't use secrets", err)

    def test_ask_says_when_it_is_kept_and_otherwise_asks_with_a_label(self):
        code, out, err = self.inside(["ask", "GH_TOKEN", "--why", "push"])
        self.assertEqual(code, 0, err)
        self.assertIn("GH_TOKEN is already kept for you", out)
        code, out, err = self.inside(["ask", "NEW_KEY", "--why", "deploy the worker"])
        self.assertEqual(code, 0, err)
        self.assertIn("Asked the person for NEW_KEY", out)
        self.assertEqual(self.labels_now().get("shepherdr.secret.ask.NEW_KEY"), "deploy the worker")
        code, out, err = self.inside(["cancel", "NEW_KEY"])
        self.assertEqual(code, 0, err)
        self.assertNotIn("shepherdr.secret.ask.NEW_KEY", self.labels_now())

    def test_set_keeps_a_value_from_stdin_for_the_machine_and_it_is_listed(self):
        code, out, err = self.inside(["set", "NEW_TOKEN", "--machine"], stdin=(TOKEN + "\n").encode())
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "Kept NEW_TOKEN for this machine.")
        self.assertEqual(self.vault_rows()[("NEW_TOKEN", "machine", None)], TOKEN)
        code, out, err = self.inside(["list"])
        self.assertIn("NEW_TOKEN (this machine)", out)

    def test_set_keeps_a_multi_line_value_whole(self):
        pem = "-----BEGIN KEY-----\nabc\ndef\n-----END KEY-----"
        code, out, err = self.inside(["set", "PEM_KEY"], stdin=(pem + "\n").encode())
        self.assertEqual(code, 0, err)
        self.assertEqual(self.vault_rows()[("PEM_KEY", "everywhere", None)], pem)

    def test_set_for_its_own_space_works_and_for_another_space_is_refused(self):
        code, out, err = self.inside(["set", "SPACE_KEY", "--space", SPACE], stdin=b"value-one-aaaa\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.vault_rows()[("SPACE_KEY", "space", SPACE)], "value-one-aaaa")
        code, out, err = self.inside(["set", "SPACE_KEY", "--space", OTHER], stdin=b"value-two-bbbb\n")
        self.assertEqual(code, 1)
        self.assertIn("only for its own space, its own machine or Everywhere", err)
        self.assertNotIn(("SPACE_KEY", "space", OTHER), self.vault_rows())

    def test_set_for_another_machine_is_refused(self):
        code, out, err = self.inside(["set", "M_KEY", "--machine", "some-other-box"], stdin=b"value-three-cccc\n")
        self.assertEqual(code, 1)
        self.assertIn("not for another machine", err)
        self.assertNotIn(("M_KEY", "machine", None), self.vault_rows())

    def test_set_takes_its_value_only_from_stdin(self):
        with open(os.path.join(self.dir, "v"), "w") as f:
            f.write("value-four-dddd")
        code, out, err = self.inside(["set", "F_KEY", "--value-file", os.path.join(self.dir, "v")])
        self.assertEqual(code, 1)
        self.assertIn("give the value on stdin", err.lower())
        code, out, err = self.inside(["set", "F_KEY"], stdin=b"")
        self.assertEqual(code, 1)
        self.assertIn("Give the value on stdin", err)
        self.assertNotIn(("F_KEY", "everywhere", None), self.vault_rows())

    def test_no_value_passes_an_argument_a_label_or_the_recorders_log(self):
        self.inside(["set", "LEAK_CHECK", "--machine"], stdin=(TOKEN + "\n").encode())
        self.inside(["run", "CLOUDFLARE_API_TOKEN", "--", "true"])
        log = json.dumps(self.asked())
        for v in (TOKEN, "mine-space-value", "everywhere-value"):
            self.assertNotIn(v, log)
        self.assertNotIn(TOKEN, json.dumps(self.labels_now()))
        # the request labels are removed once answered
        self.assertNotIn("shepherdr.secret.want", self.labels_now())
        # and the pipes are gone from the wall's own folder
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith("shepherdr-secret-")], [])


class NamesAndAliases(Wall):
    """#1169 (docs/specs/cli-output.md): run and env take names apart or comma-separated, and NAME=ALIAS gives the
    command the value as ALIAS only, inside the wall and outside it alike; the help says both."""

    LENGTHS = 'echo "cf=${#CLOUDFLARE_API_TOKEN} gh=${#GH_TOKEN}"'

    def test_names_apart_or_together_mean_the_same(self):
        for wall in (False, True):
            for names in (["CLOUDFLARE_API_TOKEN", "GH_TOKEN"], ["CLOUDFLARE_API_TOKEN,GH_TOKEN"], ["CLOUDFLARE_API_TOKEN,", "GH_TOKEN"]):
                code, out, err = self.inside(["run", *names, "--", "sh", "-c", self.LENGTHS], wall=wall)
                self.assertEqual((code, out.strip()), (0, "cf=16 gh=16"), (wall, names, err))

    def test_an_alias_gives_the_command_the_value_under_that_name_only(self):
        for wall in (False, True):
            code, out, err = self.inside(["run", "CLOUDFLARE_API_TOKEN=CF_DEPLOY", "GH_TOKEN", "--", "sh", "-c",
                                          'echo "alias=${#CF_DEPLOY} own=${CLOUDFLARE_API_TOKEN-unset} gh=${#GH_TOKEN}"; echo "$CF_DEPLOY"'],
                                         wall=wall)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.splitlines(), ["alias=16 own=unset gh=16", "[CLOUDFLARE_API_TOKEN hidden]"], wall)
            self.assertNotIn("mine-space-value", out + err)

    def test_one_secret_under_two_names_gives_both(self):
        code, out, err = self.inside(["run", "GH_TOKEN=A_TOKEN,GH_TOKEN=B_TOKEN", "--", "sh", "-c", 'echo "${#A_TOKEN} ${#B_TOKEN}"'], wall=False)
        self.assertEqual((code, out.strip()), (0, "16 16"), err)

    def test_two_secrets_for_one_name_or_a_bad_alias_run_nothing(self):
        ran = os.path.join(self.dir, "ran")
        for names in ("CLOUDFLARE_API_TOKEN=TOKEN,GH_TOKEN=TOKEN", "GH_TOKEN=1BAD", "GH_TOKEN=", "=GH_TOKEN"):
            code, out, err = self.inside(["run", names, "--", "touch", ran], wall=False)
            self.assertEqual(code, 1, names)
            self.assertIn("NAME=ALIAS", err, names)
            self.assertFalse(os.path.exists(ran), names)

    def test_env_writes_the_alias(self):
        repo = os.path.join(self.dir, "repo")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        with open(os.path.join(repo, ".gitignore"), "w") as f:
            f.write(".env\n")
        code, out, err = self.inside(["env", "GH_TOKEN=GITHUB_TOKEN", "CLOUDFLARE_API_TOKEN", "--file", os.path.join(repo, ".env")], wall=False)
        self.assertEqual(code, 0, err)
        with open(os.path.join(repo, ".env")) as f:
            self.assertEqual(sorted(f.read().split()), ["CLOUDFLARE_API_TOKEN=mine-space-value", "GITHUB_TOKEN=everywhere-value"])

    def test_the_help_says_both(self):
        for verb in ("run", "env"):
            p = subprocess.run([sys.executable, SECRET, verb, "--help"], capture_output=True, text=True, env=self.env)
            said = " ".join(p.stdout.split())
            self.assertIn("NAME=ALIAS", said, verb)
            self.assertIn("apart or comma-separated", said, verb)


class NotTheTerminals(Wall):
    def test_ask_and_cancel_from_another_process_touch_no_card(self):
        code, out, err = self.inside(["ask", "NEW_KEY", "--why", "deploy"], member=False)
        self.assertEqual(code, 1)
        self.assertIn("didn't answer", err)
        self.assertNotIn("shepherdr.secret.ask.NEW_KEY", self.labels_now())
        # the card another agent has open on that terminal stays
        self.labels = {"shepherdr.secret.ask.OPEN_ONE": "its own reason"}
        code, out, err = self.inside(["cancel", "OPEN_ONE"], member=False)
        self.assertEqual(code, 1)
        self.assertEqual(self.labels_now().get("shepherdr.secret.ask.OPEN_ONE"), "its own reason")
        self.assertNotIn(["label", TERMINAL, "shepherdr.secret.ask.OPEN_ONE="], self.asked())

    def test_on_a_mac_the_boundarys_mark_changes_nothing_pids_match_there(self):
        code, out, err = self.inside(["list"], wall="sandbox-exec")
        self.assertEqual(code, 0, err)
        self.assertIn("GH_TOKEN (Everywhere)", out)
        code, out, err = self.inside(["list"], wall="sandbox-exec", member=False)
        self.assertEqual(code, 1)
        self.assertIn("This process doesn't run in terminal t7", err)

    def test_a_process_that_isnt_the_terminals_gets_nothing_and_writes_nothing(self):
        before = self.vault_rows()
        code, out, err = self.inside(["list"], member=False)
        self.assertEqual(code, 1)
        self.assertIn("didn't answer", err)
        code, out, err = self.inside(["run", "CLOUDFLARE_API_TOKEN", "--", "sh", "-c", "echo $CLOUDFLARE_API_TOKEN"], member=False)
        self.assertEqual(code, 1)
        self.assertNotIn("mine-space-value", out + err)
        code, out, err = self.inside(["set", "PLANTED", "--machine"], stdin=b"planted-value-1\n", member=False)
        self.assertEqual(code, 1)
        self.assertEqual(self.vault_rows(), before)

    def test_outside_the_wall_it_is_refused_as_before(self):
        code, out, err = self.inside(["list"], wall=False, member=False)
        self.assertEqual(code, 1)
        self.assertIn("This process doesn't run in terminal t7", err)

    def test_outside_the_wall_a_terminals_own_process_still_reads_the_vault_itself(self):
        code, out, err = self.inside(["list"], wall=False)
        self.assertEqual(code, 0, err)
        self.assertIn("GH_TOKEN (Everywhere)", out)


@unittest.skipUnless(bwrap_works(), "bubblewrap can't make a pid namespace here (a wall can't nest, or no userns)")
class RealWall(Wall):
    """The same, in bubblewrap's own pid namespace (boundary.wrap, as the runner starts an agent)."""

    def wrapped(self, args, stdin=b""):
        from shepherdr_task import boundary
        ro = {ROOT, os.path.dirname(os.path.realpath(sys.executable)), sys.prefix}
        argv = boundary.wrap(["env", "SHEPHERDR_BOUNDARY=bwrap", sys.executable, SECRET, *args], rw=[self.dir], ro=sorted(ro))
        env = {**self.env, "HC_TERMINAL_ID": TERMINAL}
        root = subprocess.Popen(["sh", "-c", 'read go; "$@"; echo "rc=$?" >&2', "sh", *argv], env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.roots.append(root)
        self.terminal(root.pid, self.labels)
        out, err = root.communicate(b"go\n" + stdin, timeout=90)
        err = err.decode()
        return int(err.rsplit("rc=", 1)[1].strip()), out.decode(), err.rsplit("rc=", 1)[0]

    def test_the_wall_cannot_write_the_vault(self):
        from shepherdr_task import boundary
        argv = boundary.wrap(["sh", "-c", f'echo planted >> "{self.vault}"'], rw=[self.dir])
        self.assertNotEqual(subprocess.run(argv, capture_output=True, timeout=60).returncode, 0)
        self.assertNotIn(b"planted", open(self.vault, "rb").read())

    def test_list_run_and_set_work_from_inside_a_real_pid_namespace(self):
        code, out, err = self.wrapped(["list"])
        self.assertEqual(code, 0, err)
        self.assertIn("CLOUDFLARE_API_TOKEN (this space)", out)
        code, out, err = self.wrapped(["run", "CLOUDFLARE_API_TOKEN", "--", "sh", "-c", 'echo "t=$CLOUDFLARE_API_TOKEN"'])
        self.assertEqual(code, 0, err)
        self.assertIn("t=[CLOUDFLARE_API_TOKEN hidden]", out)
        code, out, err = self.wrapped(["set", "WALLED_KEY", "--machine"], stdin=(TOKEN + "\n").encode())
        self.assertEqual(code, 0, err)
        self.assertEqual(self.vault_rows()[("WALLED_KEY", "machine", None)], TOKEN)

    def test_a_process_of_another_wall_naming_the_terminal_gets_nothing(self):
        # the terminal's own wall is t7's; this one is a second wall (its own pid namespace) that merely names t7
        from shepherdr_task import boundary
        idle = subprocess.Popen(["sleep", "300"])
        self.roots.append(idle)
        self.terminal(idle.pid, self.labels)
        ro = {ROOT, os.path.dirname(os.path.realpath(sys.executable)), sys.prefix}
        argv = boundary.wrap(["env", "SHEPHERDR_BOUNDARY=bwrap", sys.executable, SECRET, "set", "PLANTED", "--machine"], rw=[self.dir], ro=sorted(ro))
        before = self.vault_rows()
        p = subprocess.run(argv, env={**self.env, "HC_TERMINAL_ID": TERMINAL}, input=b"planted-value-1\n", capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.vault_rows(), before)


if __name__ == "__main__":
    unittest.main()
