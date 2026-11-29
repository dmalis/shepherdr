"""FORK.md loads in every Claude Code session in this repo: CLAUDE.md (upstream's) imports AGENTS.md, and AGENTS.md's
fork paragraph imports FORK.md with a bare `@FORK.md`. A sync that drops either import fails here. FORK.md imports
nothing itself, so the import pulls in only it, and the plain link stays for agents that read AGENTS.md as text."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import unittest  # noqa: E402

# Claude Code's import: `@path` at a line's start or after whitespace, outside code spans and blocks.
IMPORT = re.compile(r"(?:^|(?<=\s))@([^\s`]+)")


def imports(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", "", text)
    return IMPORT.findall(text), text


class RulesLoaded(unittest.TestCase):
    def test_claude_md_imports_agents_md(self):
        self.assertIn("AGENTS.md", imports("CLAUDE.md")[0])

    def test_agents_md_imports_fork_md_in_its_fork_paragraph(self):
        found, text = imports("AGENTS.md")
        self.assertIn("FORK.md", found)
        fork_paragraph = text.split("\n\n")[1]
        self.assertIn("@FORK.md", fork_paragraph)
        self.assertIn("[FORK.md](FORK.md)", fork_paragraph)   # the link, for Codex and the rest

    def test_fork_md_imports_nothing(self):
        self.assertEqual(imports("FORK.md")[0], [])


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


class VisionLoaded(unittest.TestCase):
    """VISION.md (#586): where Shepherdr is going, read by the Assistant, every worker and every reviewer here. The fork
    paragraph links it (Codex reads the text) and imports it (Claude Code), ahead of FORK.md. It holds the destination
    only, so nothing in it goes stale: no date, no section on today or later."""

    def test_the_fork_paragraph_links_and_imports_it_ahead_of_fork_md(self):
        found, text = imports("AGENTS.md")
        self.assertIn("VISION.md", found)
        fork_paragraph = text.split("\n\n")[1]
        self.assertIn("@VISION.md", fork_paragraph)
        self.assertIn("[VISION.md](VISION.md)", fork_paragraph)
        self.assertLess(fork_paragraph.index("VISION.md"), fork_paragraph.index("FORK.md"))
        self.assertLess(found.index("VISION.md"), found.index("FORK.md"))

    def test_vision_md_imports_nothing(self):
        self.assertEqual(imports("VISION.md")[0], [])

    def test_vision_md_stays_short(self):
        lines = read("VISION.md").splitlines()
        self.assertLessEqual(len(lines), 100)
        for n, line in enumerate(lines, 1):
            self.assertLessEqual(len(line), 118, f"VISION.md:{n}")

    def test_vision_md_is_the_destination_only(self):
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

    def test_fork_md_aim_and_the_shaping_skill_name_it(self):
        aim = read("FORK.md").split("\n## The aim\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("[VISION.md](VISION.md)", aim)
        skill = read(".agents/skills/shaping-a-request/SKILL.md")
        self.assertIn("[VISION.md](../../../VISION.md)", skill)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, ".agents/skills/shaping-a-request", "../../../VISION.md")))
        self.assertIn("VISION.md's \"Before ready\" questions", skill, "every brief asks for the answers")


if __name__ == "__main__":
    unittest.main()
