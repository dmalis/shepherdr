"""VISION.md (#586): where Shepherdr is going, the destination only, so nothing in it goes stale. Agents get it from
Shepherdr's Project vision plugin, not from AGENTS.md. Its edit gate (AGENTS.md: "VISION.md changes only on the
person's yes"): the fork check fails a pull request that changes VISION.md when its description has no
`The person's yes:` line with their words. Run on a throwaway git repo."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tools"))
from sync import vision  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_rules_loaded import imports  # noqa: E402


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


class VisionFile(unittest.TestCase):
    def test_it_imports_nothing(self):
        self.assertEqual(imports("VISION.md")[0], [])

    def test_it_stays_short(self):
        lines = read("VISION.md").splitlines()
        self.assertLessEqual(len(lines), 150)
        for n, line in enumerate(lines, 1):
            self.assertLessEqual(len(line), 118, f"VISION.md:{n}")

    def test_it_is_the_destination_only(self):
        text = read("VISION.md")
        self.assertNotRegex(text, r"\b\d{4}-\d{2}-\d{2}\b", "a date")
        for heading in re.findall(r"(?m)^#+\s+(.*)$", text):
            for word in ("today", "not built", "later"):
                self.assertNotIn(word, heading.lower(), heading)

    def test_before_ready_has_three_to_six_numbered_questions(self):
        section = read("VISION.md").split("\n## Before ready\n", 1)[1].split("\n## ", 1)[0]
        questions = re.findall(r"(?m)^\d+\. .*\?$", section)
        self.assertEqual(len(questions), len(re.findall(r"(?m)^\d+\. ", section)), "each item is a question")
        self.assertTrue(3 <= len(questions) <= 6, questions)

    def test_fork_md_keeps_the_yes_rule(self):
        rules = read("AGENTS.md").split("\n## Rules\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("**VISION.md changes only on the person's yes.**", rules)
        # dmalis/shepherdr#616: the setting enforces it, at Wait for my Accept here
        self.assertIn("Changes to the vision file", rules)
        self.assertIn("`tasks.vision_changes`", rules)
        self.assertIn("kept at Wait for my Accept in this repo", rules)

SYNC = os.path.join(ROOT, "tools", "pipeline")
YES = "Part of #586\n\nThe person's yes: otherwise good (on draft 4 of the vision)\n"


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


class EditGate(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="fork-vision-test-")
        self.addCleanup(shutil.rmtree, self.repo, True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "test@example.invalid")
        git(self.repo, "config", "user.name", "Test")
        self.put("x.txt", "x\n")
        self.c0 = self.commit("Start")
        self.put("VISION.md", "# Vision\n")
        self.c1 = self.commit("Vision")
        self.put("x.txt", "y\n")
        self.c2 = self.commit("Something else")

    def put(self, path, text):
        with open(os.path.join(self.repo, path), "w") as f:
            f.write(text)

    def commit(self, msg):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def test_a_vision_change_needs_the_yes(self):
        self.assertTrue(vision.yes_missing(self.repo, self.c0, self.c1, "Part of #586"))
        self.assertFalse(vision.yes_missing(self.repo, self.c0, self.c1, YES))

    def test_other_changes_need_none(self):
        self.assertFalse(vision.yes_missing(self.repo, self.c1, self.c2, ""))

    def test_removing_it_needs_the_yes_too(self):
        os.remove(os.path.join(self.repo, "VISION.md"))
        c3 = self.commit("No vision")
        self.assertTrue(vision.yes_missing(self.repo, self.c2, c3, ""))

    def test_an_unreadable_diff_is_none(self):
        self.assertIsNone(vision.yes_missing(self.repo, "0" * 40, self.c1, YES))

    def test_the_line_counts_only_as_written_with_their_words_where_it_shows(self):
        for body in ("The person's yes: otherwise good", "Why: x\nThe person's yes: \"ship it\"\nMore."):
            self.assertTrue(vision.has_yes(body), body)
        for body in ("", "The person's yes:", "The person's yes:  **", "Add `The person's yes: ok` before merging",
                     "```\nThe person's yes: ok\n```", "Example:\n\n    The person's yes: ok",
                     "We need the person's yes: ask them", "the person's yes: fine", "The person’s yes: go",
                     # review round 1: a bold list item and a hidden comment passed
                     "- **The person's yes:** go", "**The person's yes:** go", "  The person's yes: go",
                     "<!-- The person's yes: go -->", "<!--\nThe person's yes: go\n-->",
                     "<!-- unclosed\nThe person's yes: go"):
            self.assertFalse(vision.has_yes(body), body)
        self.assertTrue(vision.has_yes("<!-- template -->\nThe person's yes: go"), "a comment elsewhere is fine")
        # final check: a comment before the prefix on its line, and a comment opener shown in an example
        self.assertFalse(vision.has_yes("<!-- x -->The person's yes: go"))
        self.assertFalse(vision.has_yes("<!--\nx\n-->The person's yes: go"))
        self.assertTrue(vision.has_yes("```\n<!-- an example\n```\nThe person's yes: go"))
        self.assertTrue(vision.has_yes("Write `<!--` to hide a line.\nThe person's yes: go"))

    def run_step(self, body):
        f = os.path.join(self.repo, "body.md")
        with open(f, "w") as fh:
            fh.write(body)
        r = subprocess.run([sys.executable, SYNC, "vision-yes", "--base", self.c0, "--head", self.c1, "--body-file", f,
                            "--repo", self.repo, "--root", self.repo], capture_output=True, text=True)
        return r.returncode, json.loads(r.stdout)

    def test_the_fork_check_step_says_what_to_add(self):
        code, out = self.run_step("Part of #586\n")
        self.assertEqual((code, out["outcome"]), (1, "refused"), out)
        self.assertIn("changes VISION.md", out["why"])
        self.assertIn('add a line starting "The person\'s yes:" with their words', out["why"])
        self.assertIn("the yes itself is the person accepting this pull request", out["why"])
        code, out = self.run_step("- **The person's yes:** go\n<!-- The person's yes: go -->\n")
        self.assertEqual(code, 1, out)
        code, out = self.run_step(YES)
        self.assertEqual(code, 0, out)

    def test_the_workflow_runs_it_on_the_part_of_steps_base(self):
        with open(os.path.join(ROOT, ".github", "workflows", "fork-check.yml"), encoding="utf-8") as f:
            text = f.read()
        step = text.split("- name: a pull request that changes VISION.md quotes the person's yes\n", 1)[1]
        step = step.split("\n      - name:", 1)[0]
        self.assertIn("if: github.event_name == 'pull_request'", step)
        self.assertIn("BODY: ${{ github.event.pull_request.body }}", step)
        self.assertIn("python3 tools/pipeline vision-yes --base HEAD^1 --head HEAD --body-file", step)
        self.assertIn("exit 1", step)


if __name__ == "__main__":
    unittest.main()
