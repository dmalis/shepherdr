"""GitHub #948: on a Mac herdr-core's PATH can lack /usr/sbin, where lsof is. Each shepherdr-task lookup that asks
lsof (an agent's transcript, a process's folder, a listening port) runs here the macOS way, with no lsof on PATH: a
stand-in takes /usr/sbin/lsof's place and really runs. (The chat's own lookups: core/*.test.js.)"""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import github, leftovers, sessions  # noqa: E402

SID = "00000000-0000-0000-0000-00000000000c"


class LsofNotOnPath(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        sessions._table["at"] = None
        self.addCleanup(lambda: sessions._table.update(at=None, children={}))
        # a PATH holding ps (the lookups ask it too) and no lsof
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(bin_dir)
        os.symlink(shutil.which("ps"), os.path.join(bin_dir, "ps"))
        self.sbin = os.path.join(self.dir, "lsof")
        real_which, real_isdir = shutil.which, os.path.isdir
        for p in (mock.patch.dict(os.environ, {"PATH": bin_dir}),
                  mock.patch.object(shutil, "which", lambda n, *a, **k: real_which(self.sbin if n == "/usr/sbin/lsof" else n, *a, **k)),
                  # no /proc, as on macOS
                  mock.patch.object(os.path, "isdir", lambda p: False if str(p).startswith("/proc") else real_isdir(p)),
                  mock.patch.object(leftovers, "MAC", True)):
            p.start()
            self.addCleanup(p.stop)
        self.assertIsNone(shutil.which("lsof"))

    def lsof_says(self, text):
        out = os.path.join(self.dir, "out")
        with open(out, "w") as f:
            f.write(text)
        with open(self.sbin, "w") as f:
            f.write(f"#!/bin/sh\n{shlex.quote(shutil.which('cat', path=os.defpath))} {shlex.quote(out)}\n")
        os.chmod(self.sbin, 0o755)

    def test_a_codex_transcript_is_found(self):
        rollout = os.path.join(self.dir, f"rollout-2026-12-03T09-48-00-{SID}.jsonl")
        with open(rollout, "w") as f:
            f.write(json.dumps({"type": "session_meta", "payload": {"id": SID, "source": "cli"}}) + "\n")
        self.lsof_says(f"p999999\nf3\nn{rollout}\n")
        self.assertEqual(sessions.session_of(999999), (SID, rollout))

    def test_a_process_folder_is_found(self):
        me = os.getpid()
        self.lsof_says(f"p{me}\nfcwd\nn{self.dir}\n")
        self.assertEqual([(pid, folder) for pid, _, _, folder, _ in github._cwds()], [(me, self.dir)])

    def test_a_listening_port_is_found(self):
        self.lsof_says("p999999\nf3\nn127.0.0.1:4321\n")
        self.assertEqual(leftovers.ports_of([999999]), {4321})


if __name__ == "__main__":
    unittest.main()
