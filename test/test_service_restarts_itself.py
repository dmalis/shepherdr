"""Service restarts itself: a real throwaway service (harness.Service) ends by itself after an install's word, only once
the write under way is done, and stays without one. Its unit (systemd's Restart=always, launchd's KeepAlive) then
starts the new code; here nothing does, so the test sees the clean exit. Opt-in: SHEPHERDR_REAL_CORE=1."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)
import harness

import json
import os
import shutil
import socket
import time
import unittest

REAL_CORE = os.environ.get("SHEPHERDR_REAL_CORE") == "1"
WORD = "restart-when-free"   # bin/shepherdr install_service's word, service/restart-when-free.ts MARKER


def wait_exit(s, seconds):
    until = time.time() + seconds
    while time.time() < until:
        if s.service.poll() is not None:
            return s.service.returncode
        time.sleep(0.2)
    return None


@unittest.skipUnless(REAL_CORE and shutil.which("bun"), "a real herdr-core and bun: SHEPHERDR_REAL_CORE=1")
class RestartsItself(unittest.TestCase):
    def test_without_a_new_install_it_stays(self):
        with harness.Service(jobs=False) as s:
            self.assertIsNone(wait_exit(s, 8))
            self.assertIsNotNone(s.get("/api/health", quiet=True))

    def test_a_new_install_ends_it_only_after_the_write_under_way(self):
        with harness.Service(jobs=False) as s:
            with open(s.token_file()) as f:
                token = f.read().strip()
            body = json.dumps({"type": "send-state", "cid": "restart-when-free-check"}).encode()
            head = (f"POST /api/action HTTP/1.1\r\nHost: 127.0.0.1:{s.port}\r\nAuthorization: Bearer {token}\r\nx-shepherdr: 1\r\n"
                    f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()
            with socket.create_connection(("127.0.0.1", s.port), timeout=30) as c:
                # a write under way: its body only half there
                c.sendall(head + body[:10])
                time.sleep(1)
                with open(os.path.join(s.data, WORD), "w") as f:
                    f.write("1\n")
                self.assertIsNone(wait_exit(s, 8), "it ended with a write under way:\n" + s.service_log())
                self.assertTrue(os.path.exists(os.path.join(s.data, WORD)), "the word waits")
                c.sendall(body[10:])
                answer = b""
                while True:
                    got = c.recv(65536)
                    if not got:
                        break
                    answer += got
            self.assertIn(b"200 OK", answer.split(b"\r\n", 1)[0], answer[:300])
            self.assertIn(b'"ok":true', answer)
            self.assertEqual(wait_exit(s, 10), 0, "a clean exit once it was done:\n" + s.service_log())
            self.assertFalse(os.path.exists(os.path.join(s.data, WORD)), "the word is spent")
            self.assertFalse(os.path.exists(os.path.join(s.data, "service.json")), "its port let go")
            self.assertIn("Starting again on the new install", s.service_log())


if __name__ == "__main__":
    unittest.main()
