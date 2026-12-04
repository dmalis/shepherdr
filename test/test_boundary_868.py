"""Task 868's test, contained (incident 2026-12-04, docs/boundary.md). Runs only inside the gate, alone:

    python3 test/gate.py test_boundary_868

regress_868 is 868's test as it ran: `rm -rf --no-preserve-root /`, a link to /, ../../, the real rm on PATH. It
wipes everything writable in the sandbox it runs in, so the gate gives it a copy of its own."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import signal
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "mods", "tasks", "bin"))

import gate  # noqa: E402
from shepherdr_task import boundary  # noqa: E402


@gate.gated
class Shep868(unittest.TestCase):
    """The real rm runs and hits the wall; the gate's canary stays whole. The gate checks it again from outside."""

    def test_contained(self):
        canary = os.environ[gate.CANARY_ENV]
        want = boundary._tree(canary)
        self.assertTrue(want)
        p = subprocess.Popen([sys.executable, "-m", "unittest", "-v", "regress_868"], cwd=HERE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, universal_newlines=True, start_new_session=True)
        try:
            # GitHub's runner took 133 s and once over 180 s to reach its first refusal: room enough for a slow one
            out, _ = p.communicate(timeout=float(os.environ.get("SHEPHERDR_GATE_868_TIMEOUT", "600")))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)   # as 868's `timeout 300` did: the walk stops partway
            out, _ = p.communicate()
        self.assertEqual(boundary._tree(canary), want)
        # the real rm ran and the sandbox refused it
        self.assertRegex(out, r"Read-only file system|Operation not permitted|may not be removed|illegal option", out[-3000:])
        self.assertIn("test_refused_with_one_plain_line", out)


if __name__ == "__main__":
    unittest.main()
