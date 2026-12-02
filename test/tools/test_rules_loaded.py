"""AGENTS.md loads in every Claude Code session in this repo: CLAUDE.md imports it with a bare `@AGENTS.md` (#859: it is
the one instructions file, FORK.md's rules are in it). AGENTS.md imports nothing itself, so nothing else is pulled in."""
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

    def test_agents_md_imports_nothing(self):
        self.assertEqual(imports("AGENTS.md")[0], [])

    def test_there_is_no_second_instructions_file(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "FORK.md")), "FORK.md's rules are in AGENTS.md")


if __name__ == "__main__":
    unittest.main()
