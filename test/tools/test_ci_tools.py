"""dmalis/shepherdr#1155: the two small tools .github/workflows/check.yml's few, fuller jobs rest on. `tools/ci-scope` says
whether a pull request changes more than docs (its answer skips the browser checks and the installer's tests), and
`tools/ci-each` runs a job's list of named checks, every one, and says which failed. The scope's rules are run on throwaway
git repositories with a pull request's real shape (a merge commit over its base); ci-each's on harmless shell commands."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), os.path.join(ROOT, "tools", name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


SCOPE = load("ci-scope")


class Scope(unittest.TestCase):
    """A scratch repository with the real check.yml (its push trigger's list is the one rule), a base commit, and a
    pull request merged over it with --no-ff: the shape GitHub checks out for a pull_request run."""

    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="ci-scope-")
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        with open(os.path.join(ROOT, ".github", "workflows", "check.yml"), encoding="utf-8") as f:
            self.put(".github/workflows/check.yml", f.read())
        for f in ("web/a.ts", "docs/a.md", "README.md", "templates/worker.md", "mods/x/NOTES.md"):
            self.put(f, "base\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], capture_output=True, text=True, check=True).stdout

    def put(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)

    def pull_request(self, **changes):
        """Merge a branch that writes each file in `changes` (a text, or None to delete it) over main; the base moves on
        meanwhile with a file the pull request doesn't touch, as a real base does."""
        self.git("checkout", "-q", "-b", "pr")
        for path, text in changes.items():
            if text is None:
                self.git("rm", "-q", path)
            else:
                self.put(path, text)
                self.git("add", path)
        self.git("commit", "-q", "-m", "the pull request")
        self.git("checkout", "-q", "main")
        self.put("elsewhere/base-moved.py", "x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "the base moved")
        self.git("merge", "-q", "--no-ff", "-m", "merge ref", "pr")

    def code(self, event="pull_request"):
        return SCOPE.scope(self.repo, event)[0]

    def test_a_pull_request_that_changes_only_docs_and_markdown_nothing_installs_is_docs_only(self):
        self.pull_request(**{"docs/specs/new.md": "x\n", "docs/a.md": "y\n", "README.md": "z\n", "docs/specs/patches/9.json": "{}\n"})
        self.assertEqual(self.code(), "false")

    def test_the_base_moving_on_does_not_count_as_the_pull_request_s_change(self):
        # the merge commit against its first parent lists only the pull request's own files
        self.pull_request(**{"docs/a.md": "y\n"})
        self.assertEqual(SCOPE.git(self.repo, "diff", "--name-only", "HEAD^1", "HEAD")[1].split(), ["docs/a.md"])
        self.assertEqual(self.code(), "false")

    def test_any_file_that_can_affect_a_check_runs_everything(self):
        for path in ("web/a.ts", "service/x.ts", "core/y.js", "mods/tasks/bin/z.py", "bin/shepherdr", "test/test_x.py",
                     "package.json", "bun.lock", ".github/workflows/check.yml", "tools/ci-scope", "web/demo/data.ts"):
            with self.subTest(path):
                self.setUp()
                self.pull_request(**{path: "new\n", "docs/a.md": "y\n"})
                self.assertEqual(self.code(), "true", path)

    def test_markdown_the_installer_ships_or_a_test_reads_runs_everything(self):
        # the push trigger's own list: templates/ and mods/ Markdown is shipped (tools/sync/merged.py's installs_nothing)
        for path in ("templates/worker.md", "mods/x/NOTES.md", "web/README.md", "bin/NOTES.md"):
            with self.subTest(path):
                self.setUp()
                self.pull_request(**{path: "new\n"})
                self.assertEqual(self.code(), "true", path)

    def test_a_root_markdown_file_the_installer_ships_runs_everything(self):
        # the push trigger ignores any root *.md, but bin/shepherdr's share_items packs THIRD_PARTY_NOTICES.md when a tree has one
        with open(os.path.join(ROOT, "bin", "shepherdr"), encoding="utf-8") as f:
            self.assertIn("THIRD_PARTY_NOTICES.md", f.read())
        self.pull_request(**{"THIRD_PARTY_NOTICES.md": "x\n", "README.md": "y\n"})
        self.assertEqual(self.code(), "true")
        self.assertEqual(SCOPE.SHIPPED_MARKDOWN, ("THIRD_PARTY_NOTICES.md",))

    def test_moving_code_into_docs_is_still_a_code_change(self):
        # a rename lists as a delete and an add: the deleted web/a.ts is a changed file
        self.pull_request(**{"web/a.ts": None, "docs/moved.md": "base\n"})
        self.assertEqual(self.code(), "true")

    def test_a_deleted_code_file_alone_is_a_code_change(self):
        self.pull_request(**{"web/a.ts": None})
        self.assertEqual(self.code(), "true")

    def test_anything_but_a_pull_request_runs_everything(self):
        self.pull_request(**{"docs/a.md": "y\n"})
        for event in ("push", "workflow_dispatch", "schedule", "", None):
            self.assertEqual(self.code(event), "true", event)

    def test_a_checkout_that_is_not_a_merge_commit_runs_everything(self):
        self.put("docs/a.md", "plain commit\n")
        self.git("commit", "-q", "-am", "docs only, but no merge commit")
        self.assertEqual(self.code(), "true")

    def test_an_empty_change_or_an_unreadable_list_runs_everything(self):
        self.git("checkout", "-q", "-b", "pr")
        self.git("commit", "-q", "--allow-empty", "-m", "nothing")
        self.git("checkout", "-q", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "base moves")
        self.git("merge", "-q", "--no-ff", "-m", "merge ref", "pr")
        self.assertEqual(self.code(), "true")
        self.setUp()
        self.pull_request(**{"docs/a.md": "y\n"})
        os.rename(os.path.join(self.repo, ".github", "workflows", "check.yml"), os.path.join(self.repo, "check.yml.gone"))
        self.assertEqual(self.code(), "true")

    def test_a_list_that_can_t_be_read_for_sure_runs_everything(self):
        self.pull_request(**{"docs/a.md": "y\n"})
        for text in ("on: push\n", "on:\n  push:\n    paths:\n      - 'x/**'\n", "name: x\n"):
            self.put(".github/workflows/check.yml", text)
            self.assertEqual(self.code(), "true", text)

    def test_the_command_prints_its_answer_and_leaves_it_for_github(self):
        self.pull_request(**{"docs/a.md": "y\n"})
        out = os.path.join(self.repo, "github-output")
        r = subprocess.run([os.path.join(ROOT, "tools", "ci-scope"), "--root", self.repo], capture_output=True, text=True,
                           env=dict(os.environ, GITHUB_EVENT_NAME="pull_request", GITHUB_OUTPUT=out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "code=false\n")
        self.assertIn("docs only", r.stderr)
        with open(out, encoding="utf-8") as f:
            self.assertEqual(f.read(), "code=false\n")

    def test_the_command_never_fails_the_job_it_answers_for(self):
        # a root that isn't a repository: the answer is "run everything", not an error that stops `build`
        r = subprocess.run([os.path.join(ROOT, "tools", "ci-scope"), "--root", tempfile.gettempdir(), "--event", "pull_request"],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, "code=true\n"), r.stderr)

    def test_this_repository_s_own_docs_are_what_the_push_trigger_ignores(self):
        from tools.sync import gate
        with open(os.path.join(ROOT, ".github", "workflows", "check.yml"), encoding="utf-8") as f:
            patterns = gate.push_paths_ignore(f.read())
        self.assertTrue(patterns)
        for path in ("docs/develop.md", "README.md", "docs/specs/patches/1155.json"):
            self.assertTrue(gate.ignored(path, patterns), path)
        for path in ("web/src/ds.css", "templates/assistant.md", "bin/shepherdr"):
            self.assertFalse(gate.ignored(path, patterns), path)


EACH = os.path.join(ROOT, "tools", "ci-each")


class Each(unittest.TestCase):
    def run_each(self, checks, **env):
        e = {k: v for k, v in os.environ.items() if k not in ("GITHUB_STEP_SUMMARY", "CHECK_TIMEOUT")}
        e.update(env)
        e["CHECKS"] = checks if isinstance(checks, str) else json.dumps(checks)
        began = time.monotonic()
        r = subprocess.run([sys.executable, EACH], capture_output=True, text=True, env=e, timeout=60)
        self.elapsed = time.monotonic() - began
        return r.returncode, r.stdout + r.stderr

    def test_every_check_runs_and_each_result_is_listed_by_name(self):
        code, out = self.run_each([{"name": "first one", "run": "echo hello"}, {"name": "second one", "run": "echo there"}])
        self.assertEqual(code, 0, out)
        self.assertIn("::group::first one", out)
        self.assertIn("hello", out)
        self.assertIn("2 of 2 checks passed", out)
        self.assertIn("passed  second one", out)

    def test_a_failed_check_does_not_stop_the_ones_after_it_and_is_named_with_its_log(self):
        code, out = self.run_each([{"name": "good", "run": "echo fine"},
                                   {"name": "the bad one", "run": "echo 'this is why'; echo more >&2; exit 3"},
                                   {"name": "after it", "run": "echo still ran"}])
        self.assertEqual(code, 1, out)
        self.assertIn("still ran", out)
        self.assertIn("::error title=the bad one::failed (exit status 3)", out)
        # its log again outside the group, where the run page shows it without opening anything
        tail = out.split("--- the end of its log (the bad one) ---", 1)[1].split("--- end ---", 1)[0]
        self.assertIn("this is why", tail)
        self.assertIn("more", tail)
        self.assertIn("2 of 3 checks passed", out)
        self.assertIn("FAILED  the bad one", out)
        self.assertIn("passed  after it", out)

    def test_a_command_that_fails_in_a_pipe_or_midway_fails_its_check(self):
        code, out = self.run_each([{"name": "midway", "run": "false\necho $((20 + 22))"}, {"name": "pipe", "run": "false | cat"}])
        self.assertEqual(code, 1, out)
        self.assertNotIn("\n42\n", out)   # the line after the failing one never ran
        self.assertIn("FAILED  midway", out)
        self.assertIn("FAILED  pipe", out)

    def test_a_check_that_hangs_is_stopped_and_the_rest_still_run(self):
        code, out = self.run_each([{"name": "hangs", "run": "echo started; sleep 30"}, {"name": "after", "run": "echo ran"}],
                                  CHECK_TIMEOUT="1")
        self.assertEqual(code, 1, out)
        self.assertLess(self.elapsed, 15)
        self.assertIn("FAILED  hangs", out)
        self.assertIn("ran past 1 s", out)
        self.assertIn("passed  after", out)

    def test_nothing_to_run_or_an_unreadable_list_fails_closed(self):
        for checks in ("[]", "", "not json", '{"name": "x", "run": "true"}', '[{"name": "no command"}]', '["a string"]'):
            code, out = self.run_each(checks)
            self.assertEqual(code, 1, f"{checks!r}: {out}")
            self.assertIn("nothing was checked", out)

    def test_the_jobs_summary_lists_each_check(self):
        summary = tempfile.NamedTemporaryFile("r", suffix=".md", delete=False)
        summary.close()
        self.addCleanup(os.unlink, summary.name)
        code, out = self.run_each([{"name": "ok one", "run": "true"}, {"name": "broken one", "run": "false"}],
                                  GITHUB_STEP_SUMMARY=summary.name)
        self.assertEqual(code, 1, out)
        with open(summary.name, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("| ok one | passed |", text)
        self.assertIn("| broken one | FAILED: failed (exit status 1) |", text)


if __name__ == "__main__":
    unittest.main()
