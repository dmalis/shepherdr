"""The self-hosted runners (tools/runners/, docs/develop.md "Self-hosted runners", issue #1161): the supervisor against a
fake `gh` and a fake `docker` (nothing here reaches GitHub or a Docker daemon), and where the workflows' jobs may run."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)

import json  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402

SUPERVISOR = os.path.join(ROOT, "tools", "runners", "supervisor")
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")

# the registration token: a new one for each call, as GitHub gives
FAKE_GH = r'''#!/bin/bash
dir=$(dirname "$0")
echo "$*" >> "$dir/gh-calls"
[ -f "$dir/gh-fails" ] && { echo "gh: HTTP 403" >&2; exit 1; }
echo "SECRET-TOKEN-$$-$RANDOM-$(date +%N)"
'''

# `docker run`: records its arguments, takes the token from standard input, "runs a job" for a moment; `docker stop`: records
FAKE_DOCKER = r'''#!/bin/bash
dir=$(dirname "$0")
echo "$*" >> "$dir/docker-calls"
case "$1" in
  run)
    IFS= read -r token
    echo "$token" >> "$dir/stdin-tokens"
    /bin/sleep 0.4
    ;;
  stop) ;;
esac
'''


def put(d, name, body):
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(p, 0o755)


class Supervisor(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="runners-")
        self.addCleanup(shutil.rmtree, self.d, True)
        put(self.d, "gh", FAKE_GH)
        put(self.d, "docker", FAKE_DOCKER)
        self.env = dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], SHEPHERDR_RUNNERS_COUNT="2",
                        SHEPHERDR_RUNNERS_QUICK="0", SHEPHERDR_RUNNERS_RETRY="1",
                        SHEPHERDR_RUNNERS_LOCK=os.path.join(self.d, "lock"))

    def read(self, name):
        try:
            with open(os.path.join(self.d, name), encoding="utf-8") as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def wait_for(self, what, ok, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if ok():
                return
            time.sleep(0.05)
        self.fail(f"gave up waiting for {what}: docker {self.read('docker-calls')}, gh {self.read('gh-calls')}")

    def start(self, **env):
        return subprocess.Popen(["bash", SUPERVISOR], env={**self.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True)

    def stop(self, p):
        p.send_signal(signal.SIGTERM)
        out, _ = p.communicate(timeout=20)
        return out

    def test_each_container_is_fresh_with_a_new_token_that_only_its_standard_input_carries(self):
        p = self.start()
        self.wait_for("two runs a slot", lambda: len(self.read("stdin-tokens")) >= 4)
        out = self.stop(p)
        runs = [c for c in self.read("docker-calls") if c.startswith("run ")]
        tokens = self.read("stdin-tokens")
        self.assertEqual(len(set(tokens)), len(tokens), "a token was used twice")
        self.assertTrue(all(t.startswith("SECRET-TOKEN-") for t in tokens), tokens)
        # the token is nowhere else: not in a container's arguments, not in the supervisor's output, not in a file it wrote
        everything = "\n".join(runs) + out
        self.assertNotIn("SECRET-TOKEN", everything)
        written = [n for n in os.listdir(self.d) if n not in ("gh", "docker", "gh-calls", "docker-calls", "stdin-tokens", "lock")]
        self.assertEqual(written, [], "the supervisor left a file behind")
        # one fresh container (--rm) for each run, named by its slot
        self.assertEqual(sorted({re.search(r"--name (\S+)", c).group(1) for c in runs}), ["shepherdr-box-1", "shepherdr-box-2"])
        self.assertTrue(all(" --rm " in f" {c} " for c in runs))

    def test_the_token_is_asked_of_the_repo_not_the_organisation(self):
        p = self.start()
        self.wait_for("a token", lambda: self.read("gh-calls"))
        self.stop(p)
        for call in self.read("gh-calls"):
            self.assertEqual(call, "api -X POST repos/dmalis/shepherdr/actions/runners/registration-token --jq .token")

    def test_a_container_has_limits_and_nothing_of_the_host(self):
        p = self.start()
        self.wait_for("a run", lambda: any(c.startswith("run ") for c in self.read("docker-calls")))
        self.stop(p)
        run = next(c for c in self.read("docker-calls") if c.startswith("run "))
        for want in ("--cpus 4", "--memory 12g", "--memory-swap 12g", "--pids-limit", "--cgroup-parent gh-runners.slice", "-e RUNNER_LABELS=shepherdr-box",
                     "-e RUNNER_REPO=dmalis/shepherdr", "shepherdr-runner:local"):
            self.assertIn(want, run)
        for never in ("-v ", "--volume", "--mount", "docker.sock", "--privileged", "--network host", "--net host", "--pid host",
                      "--cap-add", "--device", "--env-file", "HOME", "TOKEN"):
            self.assertNotIn(never, run)

    def test_the_settings_change_the_count_the_limits_and_the_names(self):
        p = self.start(SHEPHERDR_RUNNERS_COUNT="3", SHEPHERDR_RUNNERS_CPUS="2", SHEPHERDR_RUNNERS_MEMORY="3g",
                       SHEPHERDR_RUNNERS_REPO="o/r", SHEPHERDR_RUNNERS_NAME="box", SHEPHERDR_RUNNERS_LABELS="a,b")
        self.wait_for("three runners", lambda: len({c.split()[c.split().index("--name") + 1] for c in self.read("docker-calls") if c.startswith("run ")}) == 3)
        self.stop(p)
        run = next(c for c in self.read("docker-calls") if c.startswith("run "))
        for want in ("--cpus 2", "--memory 3g", "-e RUNNER_NAME=box-", "-e RUNNER_LABELS=a,b", "-e RUNNER_REPO=o/r"):
            self.assertIn(want, run)
        self.assertIn("api -X POST repos/o/r/actions/runners/registration-token", self.read("gh-calls")[0])

    def test_no_token_means_no_container_and_a_retry(self):
        open(os.path.join(self.d, "gh-fails"), "w").close()
        p = self.start()
        self.wait_for("a second try", lambda: len(self.read("gh-calls")) >= 4, seconds=20)
        out = self.stop(p)
        self.assertEqual([c for c in self.read("docker-calls") if c.startswith("run ")], [])
        self.assertIn("no registration token", out)

    def test_a_second_supervisor_exits_at_once_and_touches_nothing(self):
        p = self.start()
        self.wait_for("a run", lambda: any(c.startswith("run ") for c in self.read("docker-calls")))
        calls = len(self.read("gh-calls"))
        second = self.start()
        out, _ = second.communicate(timeout=10)
        self.assertEqual(second.returncode, 75, out)
        self.assertIn("another supervisor holds", out)
        self.assertEqual([c for c in self.read("docker-calls") if c.startswith("stop ")], [], "the second one stopped a container")
        self.stop(p)
        self.assertGreaterEqual(len(self.read("gh-calls")), calls)

    def test_stopping_stops_every_container_and_starts_none_again(self):
        p = self.start()
        self.wait_for("a run a slot", lambda: len({c.split()[c.split().index("--name") + 1] for c in self.read("docker-calls") if c.startswith("run ")}) == 2)
        self.stop(p)
        self.assertEqual(p.returncode, 0)
        stops = sorted(c.split()[-1] for c in self.read("docker-calls") if c.startswith("stop "))
        self.assertEqual(stops, ["shepherdr-box-1", "shepherdr-box-2"])
        before = len(self.read("docker-calls"))
        time.sleep(1.0)
        self.assertEqual(len(self.read("docker-calls")), before, "a container started after the stop")


def expression(path, job):
    """A job's `runs-on` expression, from its workflow file."""
    with open(os.path.join(WORKFLOWS, path), encoding="utf-8") as f:
        t = f.read()
    body = t.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([\w-]+):\n", body)
    block = dict(zip(parts[1::2], parts[2::2]))[job]
    return re.search(r"(?m)^    runs-on: (.*)$", block).group(1)


def labels(expr, event, repository="dmalis/shepherdr", head=None):
    """What a `runs-on` expression picks for a run: GitHub's `&&` and `||` give back an operand, as Python's `and` and `or`
    do, so the file's own expression is evaluated (a push has no pull request in its event)."""
    inner = re.fullmatch(r"\$\{\{ (.*) \}\}", expr)
    if inner is None:
        return expr
    pr = types.SimpleNamespace(head=types.SimpleNamespace(repo=types.SimpleNamespace(full_name=head)))
    github = types.SimpleNamespace(repository=repository, event_name=event, event=types.SimpleNamespace(pull_request=pr))
    python = inner.group(1).replace("&&", " and ").replace("||", " or ")
    return eval(python, {"__builtins__": {}}, {"github": github, "fromJSON": json.loads})


class WhereJobsRun(unittest.TestCase):
    JOBS = [("check.yml", j) for j in ("build", "web", "python", "flow", "browser", "check")] + \
           [("supply-chain.yml", j) for j in ("audit", "osv", "inventory")]
    BOX = ["self-hosted", "shepherdr-box"]

    def test_this_repos_own_pushes_and_pull_requests_run_on_the_box(self):
        for path, job in self.JOBS:
            e = expression(path, job)
            self.assertEqual(labels(e, "push"), self.BOX, (path, job))
            self.assertEqual(labels(e, "pull_request", head="dmalis/shepherdr"), self.BOX, (path, job))
            self.assertEqual(labels(e, "schedule"), self.BOX, (path, job))
            self.assertEqual(labels(e, "workflow_dispatch"), self.BOX, (path, job))

    def test_a_forks_pull_request_never_does(self):
        for path, job in self.JOBS:
            e = expression(path, job)
            for head in ("someone/shepherdr", "dmalis/shepherdr-fork", "DMALIS/shepherdr-x", ""):
                self.assertEqual(labels(e, "pull_request", head=head), "ubuntu-latest", (path, job, head))

    def test_a_copy_of_the_repo_never_does_either(self):
        for path, job in self.JOBS:
            e = expression(path, job)
            for event in ("push", "pull_request", "schedule", "workflow_dispatch"):
                self.assertEqual(labels(e, event, repository="someone/shepherdr", head="someone/shepherdr"), "ubuntu-latest", (path, job, event))

    def test_the_test_gate_stays_on_githubs_runner_and_every_job_has_a_runs_on(self):
        self.assertEqual(expression("check.yml", "gate"), "ubuntu-latest")
        for path in ("check.yml", "supply-chain.yml", "fork-check.yml"):
            with open(os.path.join(WORKFLOWS, path), encoding="utf-8") as f:
                t = f.read()
            blocks = re.split(r"(?m)^  ([\w-]+):\n", t.split("\njobs:\n", 1)[1])[2::2]
            for b in blocks:
                if "    uses: " in b and "runs-on" not in b:
                    continue  # a job that calls a workflow runs nothing itself
                self.assertRegex(b, r"(?m)^    runs-on: ", (path, b[:60]))

    def test_the_forks_own_check_is_left_alone(self):
        self.assertEqual(expression("fork-check.yml", next(iter(["fork-check"]))), "ubuntu-latest")

    def test_the_inventory_job_is_among_the_jobs_tested(self):
        # the three supply-chain jobs named above are all the file has
        with open(os.path.join(WORKFLOWS, "supply-chain.yml"), encoding="utf-8") as f:
            ids = re.findall(r"(?m)^  ([\w-]+):\n", f.read().split("\njobs:\n", 1)[1])
        self.assertEqual(sorted(ids), ["audit", "inventory", "osv"])


HOOK = os.path.join(ROOT, "tools", "runners", "job-started-hook.sh")


class JobStartedHook(unittest.TestCase):
    """The rule on the runner itself: a job the workflow file sent here is refused unless it is this repo's own. The
    event is GitHub's (a file the runner writes), never the pull request's text."""

    def run_hook(self, event, payload=None, repository="dmalis/shepherdr"):
        d = tempfile.mkdtemp(prefix="hook-")
        self.addCleanup(shutil.rmtree, d, True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
        if event is not None:
            env["GITHUB_EVENT_NAME"] = event
        env["GITHUB_REPOSITORY"] = repository
        if payload is not None:
            path = os.path.join(d, "event.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(payload if isinstance(payload, str) else json.dumps(payload))
            env["GITHUB_EVENT_PATH"] = path
        r = subprocess.run(["bash", HOOK], env=env, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    @staticmethod
    def pr(head, base="dmalis/shepherdr"):
        return {"repository": {"full_name": base}, "pull_request": {"head": {"repo": None if head is None else {"full_name": head}}}}

    def test_this_repos_own_runs_pass(self):
        for event in ("push", "schedule", "workflow_dispatch"):
            self.assertEqual(self.run_hook(event, {})[0], 0, event)
        self.assertEqual(self.run_hook("pull_request", self.pr("dmalis/shepherdr"))[0], 0)

    def test_a_forks_pull_request_is_refused_and_says_why(self):
        for head in ("someone/shepherdr", "dmalis/shepherdr-fork", "DMALIS/shepherdr", None):
            code, out = self.run_hook("pull_request", self.pr(head))
            self.assertEqual(code, 1, head)
            self.assertIn("refused on this runner", out)

    def test_another_repo_or_event_is_refused(self):
        self.assertEqual(self.run_hook("pull_request", self.pr("a/b", base="a/b"), repository="dmalis/shepherdr")[0], 1)
        for event in ("pull_request_target", "issue_comment", "workflow_run", "fork", "", None):
            self.assertEqual(self.run_hook(event, self.pr("dmalis/shepherdr"))[0], 1, event)

    def test_a_payload_it_cannot_read_fails_closed(self):
        self.assertEqual(self.run_hook("pull_request", None)[0], 1)
        self.assertEqual(self.run_hook("pull_request", "not json")[0], 1)
        self.assertEqual(self.run_hook("pull_request", {})[0], 1)


class Install(unittest.TestCase):
    def test_it_refuses_while_the_first_named_unit_is_still_installed(self):
        d = tempfile.mkdtemp(prefix="runners-install-")
        self.addCleanup(shutil.rmtree, d, True)
        put(d, "systemctl", '#!/bin/bash\necho "$*" >> "$(dirname "$0")/systemctl-calls"\n[ "$1 $2 $3" = "--user cat shepherdr-runners.service" ]\n')
        put(d, "docker", '#!/bin/bash\necho "$*" >> "$(dirname "$0")/docker-calls"\n')
        env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], SHEPHERDR_RUNNERS_HOME=os.path.join(d, "home"),
                   SHEPHERDR_RUNNERS_UNITS=os.path.join(d, "units"))
        r = subprocess.run(["bash", os.path.join(ROOT, "tools", "runners", "install")], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("Move it over first", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(d, "docker-calls")), "it built an image before refusing")
        self.assertEqual(open(os.path.join(d, "systemctl-calls"), encoding="utf-8").read().split("\n")[:-1],
                         ["--user cat shepherdr-runners.service"], "it did something to a unit")


class Files(unittest.TestCase):
    def test_the_unit_is_its_own_and_the_installer_touches_no_other(self):
        d = os.path.join(ROOT, "tools", "runners")
        unit = open(os.path.join(d, "gh-runners.service"), encoding="utf-8").read()
        self.assertIn("ExecStart=%h/.local/share/self-hosted-runners/supervisor", unit)
        slice_ = open(os.path.join(d, "gh-runners.slice"), encoding="utf-8").read()
        self.assertRegex(slice_, r"(?m)^MemoryMax=\d+G$")
        self.assertIn("MemorySwapMax=0", slice_)
        installer = open(os.path.join(d, "install"), encoding="utf-8").read()
        self.assertIn("gh-runners.slice", installer)
        units = set(re.findall(r"[\w-]+\.service", installer))
        # the old name appears only in the refusal that asks the person to move it over (Install, below)
        self.assertEqual(units, {"gh-runners.service", "shepherdr-runners.service"})
        for f in ("supervisor", "install", "entrypoint.sh", "job-started-hook.sh"):
            self.assertEqual(subprocess.run(["bash", "-n", os.path.join(d, f)]).returncode, 0, f)

    def test_the_image_reads_its_token_from_standard_input_and_registers_one_ephemeral_runner(self):
        e = open(os.path.join(ROOT, "tools", "runners", "entrypoint.sh"), encoding="utf-8").read()
        self.assertIn("read -r token", e)
        self.assertIn("--ephemeral", e)
        self.assertNotIn("RUNNER_TOKEN", e)
        self.assertIn("ACTIONS_RUNNER_HOOK_JOB_STARTED=$PWD/job-started-hook.sh", e)
        self.assertIn("job-started-hook.sh", open(os.path.join(ROOT, "tools", "runners", "Dockerfile"), encoding="utf-8").read())

    def test_the_tool_cache_is_where_github_keeps_it(self):
        """setup-python's Python has /opt/hostedtoolcache/... baked in as its libpython rpath (see the Dockerfile)."""
        d = open(os.path.join(ROOT, "tools", "runners", "Dockerfile"), encoding="utf-8").read()
        self.assertIn("ENV AGENT_TOOLSDIRECTORY=/opt/hostedtoolcache", d)
        self.assertIn("chown runner:docker /opt/hostedtoolcache", d)

    def test_the_runner_user_is_not_in_the_sudo_group_but_keeps_sudo(self):
        d = open(os.path.join(ROOT, "tools", "runners", "Dockerfile"), encoding="utf-8").read()
        self.assertIn("gpasswd -d runner sudo", d)
        self.assertIn("/etc/sudoers.d/runner", d)

    def test_the_image_has_no_system_libpython(self):
        """A system libpython3.12 (python3-dev brings it) is loaded by setup-python's Python once `env -i` drops
        LD_LIBRARY_PATH, a different patch version: it segfaults (exit -11) in the tests that run under `env -i`."""
        import re
        d = open(os.path.join(ROOT, "tools", "runners", "Dockerfile"), encoding="utf-8").read()
        code = "\n".join(l for l in d.splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"python3[.\d]*-dev|libpython", code))


if __name__ == "__main__":
    unittest.main()
