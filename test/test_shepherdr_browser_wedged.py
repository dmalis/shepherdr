"""shepherdr-browser recovers a tab that stopped responding (dmalis/shepherdr: reliable proof, #332). A page whose scripts
never stop wedged its tab: agent-browser answered page_wedged and couldn't close it, and its session remembered that
tab (<socket dir>/<session>.target) past `close`, so close, then open, failed again and again ("tab is not
responding"). Against a fake agent-browser (test/fake_ab.py) and a stand-in for the browser-level steps
($SHEPHERDR_BROWSER_FRAME, which also closes a tab when given "close"):
- the agent's close closes its tab by the browser itself and forgets the session's remembered tab;
- a command that finds its tab wedged gets a new tab (viewport set again) and says so; an open goes on in it;
- an open that only timed out is a wedge only when the page doesn't answer a frame either;
- the agent's own close is no "your space's browser was restarted"."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import shutil
import subprocess
import tempfile
import unittest

import fake_ab

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HB = os.path.join(ROOT, "bin", "shepherdr-browser")
SESSION = "shepherdr-dev-shop-2"

# The fake's command: logs it; `get`, `snapshot` or `open` fail as the next line of `fails` says ("wedged",
# "timeout"), once per line.
BODY = r'''
[ "$1" = tab ] && [ "${2-}" = list ] && exit 0
printf '%%s\n' "$*" >> %(log)s
case "$1" in get|snapshot|open)
  what=$(sed -n 1p %(fails)s 2>/dev/null)
  [ -n "$what" ] && sed -i.bak 1d %(fails)s
  if [ "$what" = hang ]; then exec sleep 30; fi
  if [ "$what" = wedged ]; then echo "✗ page_wedged: the active tab (http://x/) stopped responding; close it or switch tabs to continue" >&2; exit 1; fi
  if [ "$what" = timeout ]; then echo "✗ Operation timed out. The page may still be loading or the element may not exist." >&2; exit 1; fi ;;
esac
exit 0
'''


class Wedged(unittest.TestCase):
    SH = "sh"

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="shep-browser-wedged-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.log = os.path.join(self.home, "ab.log")
        self.fails = os.path.join(self.home, "fails")
        self.bin = os.path.join(self.home, "agent-browser")
        with open(self.bin, "w") as f:
            f.write(fake_ab.script(BODY % {"log": self.log, "fails": self.fails}))
        os.chmod(self.bin, 0o755)
        # the browser-level steps: a frame (the page's size, none when $FAKE_PAGE is empty) or a close ($FAKE_CLOSE=no
        # fails it), logged
        self.front = os.path.join(self.home, "front")
        with open(self.front, "w") as f:
            f.write('#!/bin/sh\necho "front $SHEPHERDR_BROWSER_FRAME_TAB $*" >> %s\n'
                    'if [ "$1" = close ]; then [ "${FAKE_CLOSE-}" = no ] && exit 1; echo closed; exit 0; fi\n'
                    'echo "${FAKE_PAGE-1280 720 1 1280 720}"\n' % self.log)
        os.chmod(self.front, 0o755)
        self.root = os.path.join(self.home, ".herdr", "browser")
        self.sockets = os.path.join(self.home, "sockets")
        os.makedirs(self.sockets)

    def fail_with(self, *what):
        with open(self.fails, "w") as f:
            f.write("\n".join(what) + "\n")

    def run_it(self, *args, **env):
        e = {"HOME": self.home, "PATH": os.environ["PATH"], "SHEPHERDR_BROWSER_BIN": self.bin, **fake_ab.ENV,
             "SHEPHERDR_BROWSER_FRAME": self.front, "AGENT_BROWSER_SOCKET_DIR": self.sockets, **env}
        return subprocess.run([self.SH, HB, "--task", "dev-shop#2", "--space", "sp1", *args], env=e, capture_output=True, text=True, timeout=60)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def remembered(self, d=None):
        """agent-browser's remembered tab of the session, as it leaves it."""
        p = os.path.join(d or self.sockets, SESSION + ".target")
        with open(p, "w") as f:
            f.write('{"targetId":"T1","url":"http://x/","pinned":false}')
        return p

    # ---- the agent's close ----

    def test_close_closes_the_tab_by_the_browser_and_forgets_it(self):
        self.assertEqual(self.run_it("get", "url").returncode, 0)
        target = self.remembered()
        open(self.log, "w").close()
        p = self.run_it("close")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("front T1 close", self.calls())
        self.assertNotIn("tab close", self.calls(), "the browser closed it: agent-browser isn't asked (it can't close a wedged tab)")
        self.assertFalse(os.path.exists(target), "the session's remembered tab is forgotten")

    def test_close_falls_back_to_agent_browser_when_the_browser_cant(self):
        self.run_it("get", "url")
        with open(self.bin) as f:  # its session runs (agent-browser is asked only then)
            src = f.read()
        with open(self.bin, "w") as f:
            f.write(src.replace('*":session list") exit 0 ;;', '*":session list") echo "  %s"; exit 0 ;;' % SESSION, 1))
        open(self.log, "w").close()
        self.run_it("close", FAKE_CLOSE="no")
        self.assertIn("tab close", self.calls())

    def test_the_default_socket_folder_is_forgotten_too(self):
        self.run_it("get", "url")
        d = os.path.join(self.home, ".agent-browser")
        os.makedirs(d)
        target = self.remembered(d)
        e = {"HOME": self.home, "PATH": os.environ["PATH"], "SHEPHERDR_BROWSER_BIN": self.bin, **fake_ab.ENV, "SHEPHERDR_BROWSER_FRAME": self.front}
        subprocess.run([self.SH, HB, "--task", "dev-shop#2", "--space", "sp1", "close"], env=e, capture_output=True, text=True, timeout=60)
        self.assertFalse(os.path.exists(target))

    def test_close_also_closes_a_tab_the_agent_moved_to(self):
        # `tab new` moved the session to T2: the tab it remembers is closed too, never left hanging
        self.run_it("get", "url")
        with open(os.path.join(self.sockets, SESSION + ".target"), "w") as f:
            f.write('{"targetId": "T2", "url": "http://x/"}')
        open(self.log, "w").close()
        self.run_it("close")
        self.assertEqual([c for c in self.calls() if c.startswith("front")], ["front T1 close", "front T2 close"])

    def test_a_new_tab_forgets_what_the_session_remembered(self):
        target = self.remembered()
        self.assertEqual(self.run_it("get", "url").returncode, 0)
        self.assertFalse(os.path.exists(target), "a session that starts again doesn't wake a tab it had")

    def test_the_agents_own_close_is_no_restart(self):
        self.run_it("get", "url")
        self.run_it("close")
        p = self.run_it("snapshot")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("restarted", p.stderr)

    # ---- a command that finds its tab wedged ----

    def test_a_wedged_command_gets_a_new_tab_and_says_so(self):
        self.run_it("set", "viewport", "390", "844")
        target = self.remembered()
        self.fail_with("wedged")
        open(self.log, "w").close()
        p = self.run_it("get", "title")
        self.assertEqual(p.returncode, 1)
        self.assertIn("page_wedged", p.stderr)
        self.assertIn("your page stopped responding (a script that never stops, or a page too heavy to draw), so its tab was "
                      "closed and a new one opened on a blank page (set again: viewport 390 844). get didn't run: open your "
                      "page again, then run it again.", p.stderr)
        self.assertEqual(self.calls(), ["get title", "front T1 close", "set viewport 390 844"])
        self.assertFalse(os.path.exists(target))
        self.assertEqual(self.run_it("get", "title").returncode, 0, "the new tab works")

    def test_an_open_on_a_wedged_tab_goes_on_in_a_new_one(self):
        self.fail_with("wedged")
        p = self.run_it("open", "http://127.0.0.1:1/")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("your page had stopped responding (a script that never stops?), so its tab was closed and a new one opened; opening your page there", p.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("open")], ["open http://127.0.0.1:1/"] * 2)

    def test_wedged_twice_is_said_not_looped(self):
        self.fail_with("wedged", "wedged")
        p = self.run_it("open", "http://127.0.0.1:1/")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(len([c for c in self.calls() if c.startswith("open")]), 2)

    def test_an_open_that_timed_out_on_a_page_that_answers_is_no_wedge(self):
        self.fail_with("timeout")
        p = self.run_it("open", "http://127.0.0.1:1/")
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("stopped responding", p.stderr)
        self.assertNotIn("front T1 close", self.calls())

    def test_an_open_the_watchdog_stopped_on_a_page_that_doesnt_answer_is_a_wedge(self):
        self.fail_with("hang")
        p = self.run_it("open", "http://127.0.0.1:1/", FAKE_PAGE="", SHEPHERDR_BROWSER_OPEN_WAIT="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("opening your page there", p.stderr)
        self.assertIn("front T1 close", self.calls())

    def test_an_open_the_watchdog_stopped_on_a_page_that_answers_says_so_as_before(self):
        self.fail_with("hang")
        p = self.run_it("open", "http://127.0.0.1:1/", SHEPHERDR_BROWSER_OPEN_WAIT="1")
        self.assertEqual(p.returncode, 124)
        self.assertIn("didn't finish within 1 s", p.stderr)
        self.assertNotIn("front T1 close", self.calls())

    def test_an_open_that_timed_out_on_a_page_that_doesnt_answer_is_a_wedge(self):
        self.fail_with("timeout")
        p = self.run_it("open", "http://127.0.0.1:1/", FAKE_PAGE="")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("opening your page there", p.stderr)
        self.assertIn("front T1 close", self.calls())


class WedgedUnderBash(Wedged):
    """The same, under bash (macOS runs shepherdr-browser with bash 3.2 as sh)."""
    SH = "bash"


if __name__ == "__main__":
    unittest.main()
