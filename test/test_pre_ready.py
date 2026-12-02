"""The pre-ready checks (dmalis/shepherdr#897): a repo's `.shepherdr/pre-ready` is the one list of the checks its pull
request must pass on GitHub anyway; ready runs it first (shepherdr_task/pre_ready.py) and refuses with its words, and
check.yml runs the same file. Real programs run in scratch folders; nothing here touches GitHub or the install."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import importlib.machinery
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import pre_ready  # noqa: E402

PY = sys.executable
SCRIPT = os.path.join(ROOT, pre_ready.FILE)


def the_list():
    """This repo's executable, as a module (it has no .py to import by)."""
    spec = importlib.util.spec_from_loader("pre_ready_list", importlib.machinery.SourceFileLoader("pre_ready_list", SCRIPT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LIST = the_list()


def check(id, code, **more):
    """A check that runs a one-line Python program: it prints and exits as `code` says."""
    return {"id": id, "title": f"title of {id}", "run": [PY, "-c", code, *more.pop("args", [])], **more}


def put(root, rel, text, mode=None):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def git_repo(self):
        for cmd in (["init", "-q", "-b", "main"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "b"]):
            subprocess.run(["git", *cmd], cwd=self.root, check=True, capture_output=True)


class RunningChecks(Scratch):
    def run_checks(self, *checks, **kw):
        return LIST.run(list(checks), self.root, **kw)

    def test_passing_and_failing_checks_say_their_own_words(self):
        ran, _ = self.run_checks(check("small", "print('ok')"),
                                 check("size", "import sys; print('code 1210 over the ceiling 1084 by 126', file=sys.stderr); sys.exit(1)"))
        self.assertEqual([(r["id"], r["ok"]) for r in ran], [("small", True), ("size", False)])
        self.assertIn("code 1210 over the ceiling 1084 by 126", ran[1]["output"])

    def test_a_program_that_is_not_there_fails_naming_it(self):
        ran, _ = self.run_checks({"id": "gone", "title": "needs a tool", "run": ["no-such-tool-here", "--x"]})
        self.assertFalse(ran[0]["ok"])
        self.assertIn("no-such-tool-here", ran[0]["output"])

    def test_a_check_that_hangs_fails_and_is_stopped(self):
        ran, _ = self.run_checks(check("slow", "import time; time.sleep(30)"), timeout=1)
        self.assertFalse(ran[0]["ok"])
        self.assertIn("didn't finish", ran[0]["output"])

    def test_only_the_named_checks_run(self):
        ran, _ = self.run_checks(check("a", "import sys; sys.exit(1)"), check("b", "pass"), only=["b"])
        self.assertEqual([r["id"] for r in ran], ["b"])


class Values(Scratch):
    """The placeholders: {base}, {branch} and {title}."""

    def seen(self, **given):
        out = os.path.join(self.root, "argv.json")
        ran, _ = LIST.run([check("show", "import json, sys; json.dump(sys.argv[2:], open(sys.argv[1], 'w'))",
                                 args=[out, "--not-above", "{base}", "--pr={branch}", "--title={title}"])], self.root, **given)
        self.assertTrue(ran[0]["ok"], ran)
        with open(out) as f:
            return json.load(f)

    def test_values_go_into_the_arguments(self):
        self.assertEqual(self.seen(base="refs/heads/main", branch="task/x", title="Fix it"),
                         ["--not-above", "refs/heads/main", "--pr=task/x", "--title=Fix it"])

    def test_an_argument_with_no_value_is_left_out(self):
        self.assertEqual(self.seen(base="abc"), ["--not-above", "abc"])

    def test_a_check_that_needs_a_base_is_skipped_without_one_and_said(self):
        out = os.path.join(self.root, "ran")
        marker = "import sys; open(sys.argv[1], 'w').write('x')"
        for base in (None, "", "0" * 40):
            ran, skipped = LIST.run([check("needs", marker, args=[out, "{base}"], needs=["base"]),
                                     check("free", marker, args=[out + "-free"])], self.root, base=base)
            self.assertEqual(([r["id"] for r in ran], skipped), (["free"], ["needs"]))
        self.assertFalse(os.path.exists(out))
        self.assertTrue(os.path.exists(out + "-free"))


class Prepare(Scratch):
    """A check that needs something made first (the first screen's needs the built app) says how."""

    def test_prepare_runs_first_and_a_failing_one_fails_the_check(self):
        mark = os.path.join(self.root, "made")
        make = [[PY, "-c", "import sys; open(sys.argv[1], 'w').write('x')", mark]]
        ran, _ = LIST.run([check("built", "import os, sys; sys.exit(0 if os.path.exists(sys.argv[1]) else 1)", args=[mark], prepare=make)], self.root)
        self.assertTrue(ran[0]["ok"])
        ran, _ = LIST.run([check("built", "pass", prepare=[[PY, "-c", "import sys; print('no room on disk'); sys.exit(3)"]])], self.root)
        self.assertFalse(ran[0]["ok"])
        self.assertIn("no room on disk", ran[0]["output"])

    def test_without_prepare_a_built_tree_is_taken_as_it_is(self):
        """GitHub's own build job built it already: the same list, read without its prepare step."""
        mark = os.path.join(self.root, "made")
        ran, _ = LIST.run([check("built", "pass", prepare=[[PY, "-c", "import sys; open(sys.argv[1], 'w').write('x')", mark]])], self.root,
                          prepare=False)
        self.assertTrue(ran[0]["ok"])
        self.assertFalse(os.path.exists(mark))


class ReadyAsksIt(Scratch):
    """ready's side: the repo's executable, run in the task's worktree, with the task's base, branch and pull request title."""

    class S:
        def __init__(self, folder):
            self.loc = {"folder": folder}

        def ref(self, t):
            return "SD-1"

    def executable(self, body):
        put(self.root, pre_ready.FILE, "#!/bin/sh\n" + body, 0o755)

    def refusal(self, **task):
        return pre_ready.refusal(self.S(self.root), {"branch": "task/fix-it", "title": "SD-1: Fix it", **task}, self.root)

    def test_a_repo_without_one_is_unaffected(self):
        self.git_repo()
        self.assertIsNone(self.refusal())
        put(self.root, pre_ready.FILE, "#!/bin/sh\nexit 1\n", 0o644)   # there, but not an executable: not a list of checks
        self.assertIsNone(self.refusal())

    def test_it_gets_the_task_s_base_branch_and_title_and_passing_goes_on(self):
        self.git_repo()
        out = os.path.join(self.root, "argv")
        self.executable(f'printf "%s\\n" "$@" > {out}\n')
        self.assertIsNone(self.refusal())
        with open(out) as f:
            self.assertEqual(f.read().split("\n")[:-1], ["--base", "refs/heads/main", "--branch", "task/fix-it", "--title", "Fix it"])

    def test_a_failure_refuses_with_its_numbers_and_nothing_is_handed_in(self):
        self.git_repo()
        self.executable("echo 'mods/tasks 43349 over its ceiling 43022'\necho 'delete code, the ceiling never rises' >&2\nexit 1\n")
        said = self.refusal()
        self.assertIn("mods/tasks 43349 over its ceiling 43022", said)
        self.assertIn("delete code, the ceiling never rises", said)
        self.assertIn("Nothing was handed in", said)

    def test_a_long_output_carries_its_end(self):
        self.git_repo()
        self.executable("i=0\nwhile [ $i -lt 500 ]; do echo \"line $i\"; i=$((i+1)); done\nexit 1\n")
        said = self.refusal()
        self.assertIn("line 499", said)
        self.assertNotIn("line 3\n", said)

    def test_one_that_cannot_run_is_refused_not_skipped(self):
        self.git_repo()
        put(self.root, pre_ready.FILE, "#!/no/such/interpreter\n", 0o755)
        self.assertIn("couldn't run", self.refusal())

    def test_ready_asks_before_it_asks_for_a_review_round_s_worth_of_work(self):
        """The wiring: hand_in.cmd_ready refuses on it ahead of the vision and review refusals."""
        import inspect
        from shepherdr_task import hand_in
        src = inspect.getsource(hand_in.cmd_ready)
        self.assertIn("pre_ready.refusal(s, t, wt)", src)
        self.assertIn("or sized or", src[src.index("refused = unmoved"):src.index("vision.ready_refusal(")])
        self.assertLess(src.index("or sized or"), src.index("review_records.refusal("))


class ThisRepo(unittest.TestCase):
    """This repo's own list: the two size checks, the same ones check.yml names, in a file both read."""

    def test_the_size_checks_are_there_as_check_yml_ran_them(self):
        got = {c["id"]: c for c in LIST.CHECKS}
        self.assertEqual(got["ratchet-ceiling"]["run"], ["python3", "test/ratchet.py", "--not-above", "{base}", "--pr={branch}", "--title={title}"])
        self.assertEqual(got["ratchet-ceiling"]["needs"], ["base"])
        self.assertEqual(got["ratchet-counts"]["run"], ["python3", "test/ratchet.py"])
        self.assertEqual(got["first-screen"]["run"], ["bun", "web/first-screen.ts"])
        self.assertIn(["bun", "run", "build"], got["first-screen"]["prepare"])

    def test_it_is_an_executable_file(self):
        self.assertTrue(os.stat(SCRIPT).st_mode & stat.S_IXUSR)

    def test_check_yml_runs_the_list_and_keeps_no_copy_of_its_commands(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check.yml")) as f:
            yml = f.read()
        self.assertEqual(yml.count(".shepherdr/pre-ready"), 4)   # a comment and a command in each of the two jobs
        for copy in ("test/ratchet.py --not-above", "bun web/first-screen.ts"):
            self.assertNotIn(copy, yml)


class TheRatchetOver(Scratch):
    """The real list on the real ratchet, in a scratch repo whose main has a lower ceiling than its branch."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, "test"))
        shutil.copy(os.path.join(ROOT, "test", "ratchet.py"), os.path.join(self.root, "test", "ratchet.py"))
        ceiling = {"ceiling": {t: {"code": 10, "duplicated": 0} for t in ("mods/tasks", "service", "core", "web", "total")}}
        put(self.root, "test/ratchet.json", json.dumps(ceiling))
        put(self.root, "service/a.ts", "export const a = 1\n" * 3)
        shutil.copytree(os.path.join(ROOT, ".shepherdr"), os.path.join(self.root, ".shepherdr"))
        for cmd in (["init", "-q", "-b", "main"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base"]):
            subprocess.run(["git", *cmd], cwd=self.root, check=True, capture_output=True)

    def ask(self):
        return pre_ready.refusal(ReadyAsksIt.S(self.root), {"branch": "task/x", "title": "Fix it"}, self.root)

    def test_a_ceiling_above_main_s_refuses_with_the_check_s_own_words(self):
        with open(os.path.join(self.root, "test", "ratchet.json")) as f:
            data = json.load(f)
        data["ceiling"]["total"]["code"] = 140
        put(self.root, "test/ratchet.json", json.dumps(data))
        said = self.ask()
        self.assertIn("The code-size ceiling was not raised", said)
        self.assertIn("the ceiling is raised by", said)

    def test_counts_over_the_ceiling_refuse_with_the_numbers(self):
        put(self.root, "service/b.ts", "".join(f"export const v{i} = {i}\n" for i in range(40)))
        said = self.ask()
        self.assertIn("The code is not above the code-size ceiling", said)
        self.assertIn("Above the ceiling by", said)

    def test_below_both_the_two_ratchet_checks_pass(self):
        r = subprocess.run([os.path.join(self.root, pre_ready.FILE), "--base", "refs/heads/main", "--branch", "task/x", "--title", "Fix it",
                            "--only", "ratchet-ceiling", "--only", "ratchet-counts"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("ok: The code-size ceiling was not raised", r.stdout)


if __name__ == "__main__":
    unittest.main()
