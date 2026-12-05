"""An agent's session log is found inside the wall too (Answered waits close themselves): an agent run in a pid namespace
of its own (boundary.py: bwrap --unshare-all) names its Claude Code session file by its pid in there, so the host's
pid finds nothing. Without its log, nothing written to it is ever seen, and an answered wait never closes. Throwaway
folders stand in for /proc and ~/.claude; no process is read."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import task_kit

sys.path.insert(0, task_kit.BIN)

from shepherdr_task import sessions  # noqa: E402

HOST_PID = 4194999   # above any pid_max: never a real process here
SID = "c0600364-2cc3-4569-bf0d-4227cf8fee64"


class WalledAgentsLog(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.home, self.proc = os.path.join(self.dir, "home"), os.path.join(self.dir, "proc")
        os.makedirs(os.path.join(self.home, ".claude", "sessions"))
        self.log = os.path.join(self.home, ".claude", "projects", "-work-task", SID + ".jsonl")
        os.makedirs(os.path.dirname(self.log))
        open(self.log, "w").close()
        for p in (mock.patch.object(sessions, "HOME", self.home), mock.patch.object(sessions, "PROC", self.proc),
                  mock.patch.object(sessions, "kids", lambda pid: []),
                  mock.patch.object(sessions, "own_claude_dir", lambda pid: None)):
            p.start()
            self.addCleanup(p.stop)

    def process(self, pid, inside=None, ns="pid:[4026533069]"):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(os.path.join(d, "ns"), exist_ok=True)
        with open(os.path.join(d, "status"), "w") as f:
            f.write(f"Name:\tclaude\nNSpid:\t{pid}" + (f"\t{inside}" if inside else "") + "\n")
        os.symlink(ns, os.path.join(d, "ns", "pid"))

    def session_file(self, pid, domain):
        with open(os.path.join(self.home, ".claude", "sessions", f"{pid}.json"), "w") as f:
            json.dump({"pid": pid, "sessionId": SID, "pidDomain": domain}, f)

    def test_an_agent_inside_the_wall_is_found_by_its_own_pid_there(self):
        self.process(HOST_PID, inside=210)
        self.session_file(210, "linux:machine:pid:[4026533069]")
        self.assertEqual(sessions.session_of(HOST_PID), (SID, self.log))

    def test_another_namespace_s_agent_with_the_same_pid_is_not_it(self):
        self.process(HOST_PID, inside=210)
        self.session_file(210, "linux:machine:pid:[4026533113]")
        self.assertEqual(sessions.session_of(HOST_PID), (None, None))

    def test_an_agent_outside_the_wall_is_found_by_its_pid_as_before(self):
        self.process(HOST_PID)
        self.session_file(HOST_PID, "linux:machine:pid:[4026531836]")
        self.assertEqual(sessions.session_of(HOST_PID), (SID, self.log))


if __name__ == "__main__":
    unittest.main()
