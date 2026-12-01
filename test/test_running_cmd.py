"""A command its worker runs is work, not a stall (dmalis/shepherdr#756): running_cmd.py, read by news.stall_of().
The process tree is faked (`ps`), as CodexCodeMode's tests fake it; nothing here reads an agent's screen."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import test_shepherdr_task as th

sys.path.insert(0, th.BIN)

from shepherdr_task import news, running_cmd  # noqa: E402

# A real Claude Code Bash call's shell, as ps shows it (paths made up)
CLAUDE_SHELL = ("/usr/bin/zsh -c source /home/u/.claude/shell-snapshots/snapshot-zsh-1-x.sh 2>/dev/null || true && "
                "\\builtin setopt NO_EXTENDED_GLOB 2>/dev/null || true && eval 'cd test && python3 -m unittest "
                "test_shepherdr_task 2>&1 | tail -'\"'\"'5'\"'\"'' < /dev/null && pwd -P >| /tmp/claude-1-cwd")
AGENT_AT = time.mktime(time.strptime("Sun Nov 15 10:00:00 2026", "%a %b %d %H:%M:%S %Y"))


def ps(rows):
    """`ps -axo pid=,ppid=,lstart=,args=` from (pid, ppid, seconds after the agent started, args)."""
    out = []
    for pid, ppid, after, args in rows:
        out.append(f"{pid} {ppid} {time.strftime('%a %b %d %H:%M:%S %Y', time.localtime(AGENT_AT + after))} {args}")
    return "\n".join(out) + "\n"


AGENT = (100, 1, 0, "claude --model opus")
MCP = (101, 100, 1, "npm exec @playwright/mcp@latest")
TEST_RUN = (200, 100, 600, CLAUDE_SHELL)
TEST_CHILD = (201, 200, 600, "python3 -m unittest test_shepherdr_task")


class StallOf(unittest.TestCase):
    def setUp(self):
        self.ps = ps([AGENT, MCP])
        self.clock = int((AGENT_AT + 600) * 1000) + news.QUIET_MS + 60_000  # quiet past its limit since the run began
        for mod, name, value in ((running_cmd, "run", lambda args, **kw: SimpleNamespace(stdout=self.ps)),
                                 (running_cmd, "now", lambda: self.clock), (news, "now", lambda: self.clock),
                                 (news, "activity", lambda task, live: int((AGENT_AT + 600) * 1000)),
                                 (news, "starting", lambda task: False)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.task = {"id": 7, "state": "running"}
        self.live = [{"address": "t1", "foreground": {"pid": 100, "name": "claude"}}]

    def stall(self):
        return news.stall_of(self.task, {"status": "working"}, self.live)

    def test_quiet_with_only_its_tool_servers_is_a_stall(self):
        mark, words = self.stall()
        self.assertTrue(mark.startswith("quiet:"), mark)

    def test_a_live_test_run_past_the_quiet_limit_is_no_stall(self):
        self.ps = ps([AGENT, MCP, TEST_RUN, TEST_CHILD])
        self.assertIsNone(self.stall())
        found = running_cmd.running(self.live)
        self.assertEqual(found["cmd"], "cd test && python3 -m unittest test_shepherdr_task 2>&1 | tail -'5'")
        self.assertEqual(found["since"], int((AGENT_AT + 600) * 1000))
        # what its row says (core/tasks.js: "Running <command> since <time>"), kept by news_pass on the task
        v = {"status": "working"}
        news.stall_of(self.task, v, self.live)
        self.assertEqual(v["running"], {"cmd": found["cmd"], "since": found["since"]})
        quiet = {"status": "working"}
        self.ps = ps([AGENT, MCP])
        news.stall_of(self.task, quiet, self.live)
        self.assertNotIn("running", quiet)

    def test_past_the_commands_own_limit_it_is_a_stall_with_that_cause(self):
        self.ps = ps([AGENT, MCP, TEST_RUN, TEST_CHILD])
        self.clock = int((AGENT_AT + 600) * 1000) + running_cmd.CMD_MAX_MS + 60_000
        mark, words = self.stall()
        self.assertEqual(mark, f"command:{int((AGENT_AT + 600) * 1000)}")
        self.assertIn("python3 -m unittest", words)
        self.assertIn("past its limit of 3 h", words)

    def test_a_running_command_also_holds_the_far_past_its_time_stall(self):
        self.ps = ps([AGENT, MCP, TEST_RUN, TEST_CHILD])
        with mock.patch.object(news, "activity", lambda task, live: self.clock):
            self.task["progress"] = {"left": 5 * 60000, "at": self.clock - 90 * 60000}
            self.assertIsNone(self.stall())

    def test_a_codex_command_under_its_code_mode_host_counts(self):
        self.ps = ps([(100, 1, 0, "codex --no-daemon"), (102, 100, 4, "codex-code-mode-host"),
                      (105, 102, 600, "/bin/bash -lc bun test core")])
        self.assertEqual(running_cmd.running(self.live)["cmd"], "bun test core")
        self.assertIsNone(self.stall())

    def test_a_server_started_later_is_no_command(self):
        """Only a shell running a command counts: a process the agent starts later without one (a tool server) never
        keeps a quiet task from its stall."""
        self.ps = ps([AGENT, (300, 100, 600, "node /x/mcp-server.js")])
        self.assertIsNone(running_cmd.running(self.live))
        self.assertTrue(self.stall()[0].startswith("quiet:"))


class CommandOf(unittest.TestCase):
    def test_words(self):
        self.assertEqual(running_cmd.command_of("/bin/zsh -lc npm run build"), "npm run build")
        self.assertIsNone(running_cmd.command_of("node server.js"))
        self.assertIsNone(running_cmd.command_of("/bin/bash"))
        self.assertIsNone(running_cmd.command_of("/bin/bash -l script.sh"))
        long = running_cmd.command_of("/bin/sh -c " + "x" * 200)
        self.assertEqual(len(long), running_cmd.WORDS)


if __name__ == "__main__":
    unittest.main()
