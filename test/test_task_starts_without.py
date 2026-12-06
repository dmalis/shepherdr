"""What each role's agent starts without (dmalis/shepherdr#1147, starts_without.py): the lists Settings keeps, passed at
launch as Claude Code's own --settings keys.

Covered: the defaults per role, the developer's own list (every kind of entry) and its levels, command output, the
developer's own Claude Code settings against Shepherdr's defaults, a resume after the list changed, other agents, a
settings file or entry that is wrong, and that a task's launch and a chat's start line pass it."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import launch, settings, starts_without, vision_start  # noqa: E402

TASK_DEFAULT = ["update-config", "keybindings-help", "fewer-permission-prompts", "schedule", "loop", "claude-approvals",
                "plugin-authoring", "artifact-design", "artifact-diagramming", "artifact-capabilities", "init", "ship",
                "steward"]
CHAT_DEFAULT = ["keybindings-help", "claude-approvals", "plugin-authoring", "artifact-design", "artifact-diagramming",
                "artifact-capabilities", "init", "ship", "steward"]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="starts-without-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.repo = os.path.join(self.dir, "repo")
        self.claude = os.path.join(self.dir, "claude-config")
        os.makedirs(self.repo)
        os.makedirs(self.claude)
        self.file = os.path.join(self.dir, "settings.json")
        for p in (mock.patch.object(settings, "SETTINGS", self.file),
                  mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.claude})):
            p.start()
            self.addCleanup(p.stop)
        self.use({})

    def use(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)

    def theirs(self, d, folder=None):
        """The developer's own Claude Code settings: their user file, or a project's."""
        path = os.path.join(folder, ".claude") if folder else self.claude
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "settings.json"), "w") as f:
            json.dump(d, f)

    def apply(self, argv, role="task", space=None):
        return starts_without.apply(argv, role, SimpleNamespace(loc={"folder": self.repo}), space)

    def given(self, argv):
        """The one --settings of a Claude argv, without the note Shepherdr keeps for the next resume."""
        self.assertEqual(argv.count("--settings"), 1, argv)
        got = json.loads(argv[argv.index("--settings") + 1])
        env = got.get("env", {})
        env.pop("SHEPHERDR_STARTS_WITHOUT", None)
        if "env" in got and not env:
            del got["env"]
        return got


class Defaults(Base):
    def test_a_task_agent_gets_names_only_for_a_few_of_claude_codes_skills_and_shorter_output(self):
        out = self.apply(["claude", "--model", "opus"])
        self.assertEqual(self.given(out), {"skillOverrides": {n: "name-only" for n in TASK_DEFAULT},
                                           "bashOutputMaxChars": 12000})
        self.assertEqual(out[:1] + out[3:], ["claude", "--model", "opus"])

    def test_a_chat_gets_its_own_shorter_list_and_claude_codes_own_output(self):
        out = self.apply(["claude"], "chat")
        self.assertEqual(self.given(out), {"skillOverrides": {n: "name-only" for n in CHAT_DEFAULT}})

    def test_nothing_is_denied_or_turned_off_by_default(self):
        for role in ("task", "chat"):
            got = self.given(self.apply(["claude"], role))
            self.assertNotIn("deniedMcpServers", got)
            self.assertNotIn("enabledPlugins", got)
            self.assertNotIn("off", got["skillOverrides"].values())

    def test_words_before_the_claude_word_stay(self):
        out = self.apply(["env", "A=1", "claude", "--model", "opus"], "chat")
        self.assertEqual(out[:3], ["env", "A=1", "claude"])
        self.assertEqual(out[3], "--settings")

    def test_codex_and_anything_else_start_as_they_were(self):
        for argv in (["codex", "--no-daemon"], ["fake-agent", "go"], []):
            self.assertEqual(self.apply(argv), argv)


class TheirList(Base):
    LIST = ["mcp:sentry", "mcp:claude.ai Slack", "skill:docx", "name-only:dataviz", "plugin:shop@market"]
    EXPECTED = {"deniedMcpServers": [{"serverName": "sentry"}, {"serverName": "claude.ai Slack"}],
                "skillOverrides": {"docx": "off", "dataviz": "name-only"},
                "enabledPlugins": {"shop@market": False}}

    def test_every_kind_of_entry_for_task_agents(self):
        self.use({"everywhere": {"tasks": {"starts_without": self.LIST, "command_output": 0}}})
        self.assertEqual(self.given(self.apply(["claude"])), self.EXPECTED)

    def test_the_chats_list_is_its_own(self):
        self.use({"everywhere": {"agents": {"chats_start_without": self.LIST}}})
        self.assertEqual(self.given(self.apply(["claude"], "chat")), self.EXPECTED)
        self.assertNotIn("deniedMcpServers", self.given(self.apply(["claude"])))

    def test_an_empty_list_leaves_nothing_out(self):
        self.use({"everywhere": {"tasks": {"starts_without": [], "command_output": 0}}})
        self.assertEqual(self.apply(["claude", "-p"]), ["claude", "-p"])

    def test_a_repos_list_and_output_win_over_everywhere(self):
        self.use({"everywhere": {"tasks": {"starts_without": ["mcp:sentry"], "command_output": 8000}},
                  "repos": {self.repo: {"tasks": {"starts_without": ["mcp:asana"], "command_output": 30000}}}})
        self.assertEqual(self.given(self.apply(["claude"])),
                         {"deniedMcpServers": [{"serverName": "asana"}], "bashOutputMaxChars": 30000})

    def test_a_spaces_list_wins_for_its_chat(self):
        self.use({"everywhere": {"agents": {"chats_start_without": ["mcp:sentry"]}},
                  "spaces": {"s1": {"folder": self.repo, "agents": {"chats_start_without": ["mcp:asana"]}}}})
        self.assertEqual(self.given(self.apply(["claude"], "chat", "s1")), {"deniedMcpServers": [{"serverName": "asana"}]})

    def test_it_joins_the_one_settings_the_start_already_has(self):
        self.use({"everywhere": {"tasks": {"starts_without": ["mcp:sentry"], "command_output": 0}}})
        had = {"fastMode": True, "deniedMcpServers": [{"serverName": "mine"}], "env": {"X": "1"}}
        out = self.apply(["claude", "--settings", json.dumps(had), "--model", "opus"])
        self.assertEqual(self.given(out), {"fastMode": True, "env": {"X": "1"},
                                           "deniedMcpServers": [{"serverName": "mine"}, {"serverName": "sentry"}]})
        self.assertEqual(out[-2:], ["--model", "opus"])

    def test_what_the_start_itself_says_about_a_skill_or_the_output_stays(self):
        had = {"skillOverrides": {"loop": "on"}, "bashOutputMaxChars": 50000}
        got = self.given(self.apply(["claude", "--settings", json.dumps(had)]))
        self.assertEqual(got["skillOverrides"]["loop"], "on")
        self.assertEqual(got["bashOutputMaxChars"], 50000)

    def test_a_wrong_entry_is_left_out_of_it(self):
        self.use({"everywhere": {"tasks": {"starts_without": ["sentry", "mcp:", 7, None, "mcp:asana"], "command_output": 0}}})
        self.assertEqual(self.given(self.apply(["claude"])), {"deniedMcpServers": [{"serverName": "asana"}]})

    def test_a_wrong_value_never_stops_a_start(self):
        self.use({"everywhere": {"tasks": {"starts_without": "mcp:asana", "command_output": "lots"}}})
        self.assertEqual(self.apply(["claude"]), ["claude"])
        with open(self.file, "w") as f:
            f.write("{not json")
        self.assertEqual(self.apply(["claude"])[0], "claude")
        self.assertEqual(self.apply(["claude", "--settings", "/no/such/file"]), ["claude", "--settings", "/no/such/file"])


class ChatsOwnSpace(Base):
    """A fresh chat's start line names no space: it runs in its space's own folder, which says which."""

    def test_a_subfolders_chat_takes_its_own_spaces_list_not_its_repos(self):
        sub = os.path.join(self.repo, "packages", "web")
        os.makedirs(sub)
        self.use({"spaces": {"root": {"folder": self.repo, "agents": {"chats_start_without": ["mcp:asana"]}},
                             "web": {"folder": sub, "agents": {"chats_start_without": ["mcp:sentry"]}}}})
        got = starts_without.apply(["claude"], "chat", SimpleNamespace(loc={"folder": self.repo}), None, sub)
        self.assertEqual(self.given(got), {"deniedMcpServers": [{"serverName": "sentry"}]})
        got = starts_without.apply(["claude"], "chat", SimpleNamespace(loc={"folder": self.repo}), None, self.repo)
        self.assertEqual(self.given(got), {"deniedMcpServers": [{"serverName": "asana"}]})

    def test_a_folder_that_is_no_spaces_follows_everywhere(self):
        self.use({"everywhere": {"agents": {"chats_start_without": ["mcp:sentry"]}}})
        got = starts_without.apply(["claude"], "chat", SimpleNamespace(loc={"folder": self.repo}), None, self.repo)
        self.assertEqual(self.given(got), {"deniedMcpServers": [{"serverName": "sentry"}]})


class WrappedPlugins(Base):
    """MCP Apps' wrap adds a --plugin-dir copy of each plugin Claude Code lists; one left out here goes with it."""

    def plugin(self, name):
        path = os.path.join(self.dir, f"copy-{name}")
        os.makedirs(os.path.join(path, ".claude-plugin"))
        with open(os.path.join(path, ".claude-plugin", "plugin.json"), "w") as f:
            json.dump({"name": name}, f)
        return path

    def test_a_left_out_plugins_copy_is_not_in_the_final_argv_for_a_chat_or_a_task(self):
        board, other = self.plugin("board"), self.plugin("other")
        for role, section, key in (("chat", "agents", "chats_start_without"), ("task", "tasks", "starts_without")):
            self.use({"everywhere": {section: {key: ["plugin:board@market"]}}})
            argv = ["claude", "--plugin-dir", board, "--plugin-dir", other, "--model", "opus"]
            got = self.apply(argv, role)
            self.assertNotIn(board, got)
            self.assertEqual(got[got.index("--plugin-dir") + 1], other)
            self.assertEqual(self.given(got)["enabledPlugins"], {"board@market": False})
            self.assertEqual(got[-2:], ["--model", "opus"])

    def test_a_copy_stays_when_its_plugin_is_not_left_out(self):
        board = self.plugin("board")
        got = self.apply(["claude", "--plugin-dir", board], "chat")
        self.assertEqual(got[got.index("--plugin-dir") + 1], board)


class TheirClaudeSettings(Base):
    def test_their_own_claude_settings_win_over_shepherdrs_defaults(self):
        self.theirs({"skillOverrides": {"loop": "on"}, "bashOutputMaxChars": 90000})
        self.theirs({"skillOverrides": {"init": "off"}}, self.repo)
        got = self.given(self.apply(["claude"]))
        self.assertNotIn("loop", got["skillOverrides"])
        self.assertNotIn("init", got["skillOverrides"])
        self.assertEqual(got["skillOverrides"]["schedule"], "name-only")
        self.assertNotIn("bashOutputMaxChars", got)

    def test_what_they_set_in_shepherdr_wins_over_their_claude_settings(self):
        self.theirs({"skillOverrides": {"loop": "on"}, "bashOutputMaxChars": 90000, "enabledPlugins": {"shop@market": True}})
        self.use({"everywhere": {"tasks": {"starts_without": ["skill:loop", "plugin:shop@market"], "command_output": 8000}}})
        self.assertEqual(self.given(self.apply(["claude"])),
                         {"skillOverrides": {"loop": "off"}, "enabledPlugins": {"shop@market": False},
                          "bashOutputMaxChars": 8000})


class Resumed(Base):
    def test_a_resume_follows_the_settings_as_they_are_now(self):
        had = {"fastMode": True, "deniedMcpServers": [{"serverName": "mine"}], "skillOverrides": {"loop": "on"}}
        self.use({"everywhere": {"tasks": {"starts_without": ["mcp:sentry", "mcp:mine", "skill:docx", "skill:loop",
                                                             "plugin:shop@market"], "command_output": 8000}}})
        first = self.apply(["claude", "--settings", json.dumps(had)])
        self.assertEqual(self.apply(first), first)   # once, however often it is applied
        self.use({"everywhere": {"tasks": {"starts_without": [], "command_output": 0}}})
        self.assertEqual(self.given(self.apply(first + ["--resume", "abc"])), had)

    def test_a_resume_with_nothing_of_the_developers_is_as_it_never_was(self):
        first = self.apply(["claude"])
        self.use({"everywhere": {"tasks": {"starts_without": [], "command_output": 0}}})
        self.assertEqual(self.given(self.apply(first)), {})


class Starts(Base):
    def launched(self, argv, role=None):
        ran = []

        def run(cmd, *a, **k):
            ran.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"address": "t9"}), "")
        s = SimpleNamespace(key=lambda t: "dev#6", dirty=False, loc={"folder": self.repo})
        task = {"id": 6, "title": "fake", "agents": []}
        same = lambda a, *_: a  # noqa: E731
        with mock.patch.multiple(launch, run=run, folder_for=lambda s, t: self.repo, agent_name=lambda *a: "dev-6-fake",
                                 track=lambda *a: None, coordinator_tab=lambda a: None, own_argv=same, in_shell=same,
                                 low_priority=same, clean_env=same, guard_argv=same, mcp_wrap=same, walled=lambda c, k: (c, None),
                                 bounded=lambda a, *x, **k: a):
            launch.launch(s, task, argv, "sp1", role=role)
        hc = ran[0]
        return hc[hc.index("--", 2) + 1:]

    def test_a_tasks_agent_is_started_with_it(self):
        self.use({"everywhere": {"tasks": {"starts_without": ["mcp:sentry"], "command_output": 0}}})
        out = self.launched(["claude", "--model", "opus"])
        self.assertEqual(self.given(out[out.index("claude"):]), {"deniedMcpServers": [{"serverName": "sentry"}]})

    def test_a_reviewer_is_left_as_it_starts(self):
        out = self.launched(["claude", "--model", "opus"], role="reviewer")
        self.assertNotIn("--settings", out)

    def test_a_chats_start_line_passes_it(self):
        self.use({"everywhere": {"agents": {"chats_start_without": ["mcp:sentry"]}, "plugins_off": ["vision"]}})
        said = io.StringIO()
        with mock.patch.object(vision_start, "folder_of", lambda cwd: self.repo), redirect_stdout(said):
            vision_start.cmd_assistant_vision(SimpleNamespace(words=["--", "claude", "--model", "opus"]))
        words = vision_start.shlex.split(said.getvalue())
        got = self.given(words)
        self.assertEqual(got["deniedMcpServers"], [{"serverName": "sentry"}])
        self.assertIn("PermissionRequest", got["hooks"])


if __name__ == "__main__":
    unittest.main()
