"""shepherdr-artifact publish is reliable, and fails loudly with a reason (dmalis/shepherdr: reliable proof):
- #393: its page picture waits at most SHOT_WAIT seconds in all, says it is under way, and says why when there is
  none (a page still busy after the limit, Chrome failing), never "no browser" when there is one;
- #245: the link check reads the page's real tags: escaped HTML in a <pre>, a comment or a script is no link (and no
  re.split DeprecationWarning on the way);
- #365: publishing a task's proof again (same title, or same folder) is its new version, not a second proof;
- #465: updating another task's proof says how to make it this task's proof too;
- #447: a folder with only a 3.1 recipe.json says the format changed; the session note asks for a page.
Runs in a throwaway store (test_shepherdr_artifact's Base); the picture's Chrome is a stand-in script."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import io
import json
import os
import subprocess
import time
import types
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from test_shepherdr_artifact import A, Base, ROOT


class Picture(Base):
    def setUp(self):
        super().setUp()
        os.environ.pop(A.WALL, None)   # outside a task's sandbox unless a test says (Base's patch puts it back)

    def chrome(self, body):
        """A stand-in Chrome: logs each start (its args), then runs body (sh)."""
        p = os.path.join(self.dir, "chrome")
        self.starts = os.path.join(self.dir, "starts")
        with open(p, "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {self.starts}\n{body}\n')
        os.chmod(p, 0o755)
        return p

    def started(self):
        with open(self.starts) as f:
            return f.read().splitlines()

    def test_a_page_still_busy_stops_at_the_limit_and_says_so(self):
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome("exec sleep 60")}), mock.patch.object(A, "SHOT_WAIT", 1):
            t = time.time()
            shots = A.shoot(self.page())
            took = time.time() - t
        self.assertLess(took, 4, "one deadline for both pictures, never another try after it (#393 waited 90 s)")
        self.assertNotIn(A.THUMB, shots)
        self.assertIn("still busy after 1 s", shots["why"])
        self.assertEqual(len(self.started()), 2, "light and dark once: a page still busy isn't tried again")
        self.assertFalse(any("--no-sandbox" in x for x in self.started()))

    def test_a_chrome_that_ends_at_once_keeps_its_sandbox_and_says_why(self):
        """Layer 4b: the page's picture is never taken with Chrome's sandbox off, a page an agent wrote being what it
        draws; a machine that refuses the sandbox gets no picture, and the reason."""
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome("exit 3")}):
            shots = A.shoot(self.page())
        self.assertEqual(shots["why"], "Chrome drew nothing (it ended with exit 3)")
        self.assertEqual(len(self.started()), 2, "light and dark, once each")
        self.assertFalse(any("--no-sandbox" in x for x in self.started()))

    def test_inside_the_wall_a_chrome_that_cant_sandbox_itself_says_so(self):
        """#1175, dmalis/shepherdr#1167: inside a task's sandbox on Linux, Chrome ends at once for want of its own sandbox:
        the reason is the wall, never the page, and the picture still keeps Chrome's sandbox on."""
        fatal = 'echo "FATAL:zygote_host_impl_linux.cc No usable sandbox!" >&2; exit 134'
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome(fatal), A.WALL: "bwrap"}):
            shots = A.shoot(self.page())
        self.assertEqual(shots["why"], A.NESTED)
        self.assertIn("can't start its own sandbox inside this task's sandbox", shots["why"])
        self.assertFalse(any("--no-sandbox" in x for x in self.started()))
        # outside the wall the same end is Chrome's own, and so is any other end inside it
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome(fatal)}):
            self.assertEqual(A.shoot(self.page())["why"], "Chrome drew nothing (it ended with exit 134)")
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome("exit 3"), A.WALL: "bwrap"}):
            self.assertEqual(A.shoot(self.page())["why"], "Chrome drew nothing (it ended with exit 3)")

    def test_inside_a_macs_wall_a_wait_names_the_likely_cause(self):
        """dmalis/shepherdr#1167: inside a Mac's task sandbox Chrome is still tried (a cause unproven on a device never
        stops it), and a wait out to the limit names Chrome's own sandbox as the likely cause, never "a script that never
        ends"; outside the wall the words are as before."""
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome("exec sleep 60"), A.WALL: "sandbox-exec"}), \
                mock.patch.object(A, "SHOT_WAIT", 1):
            shots = A.shoot(self.page())
        self.assertEqual(len(self.started()), 2)
        self.assertIn("most likely Chrome's own sandbox failing to start inside it", shots["why"])
        self.assertIn("still busy after 1 s", shots["why"])
        self.assertNotIn("a script that never ends", shots["why"])
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome("exit 3"), A.WALL: "sandbox-exec"}):
            self.assertEqual(A.shoot(self.page())["why"], "Chrome drew nothing (it ended with exit 3)")

    def test_no_browser_is_said_as_no_browser(self):
        self.assertEqual(A.shoot(self.page()), {"why": "no browser here"})

    def test_publish_says_the_picture_is_under_way_and_why_there_is_none(self):
        o = types.SimpleNamespace(dir=self.page(), id=None, title="Busy page", folder=self.folder, task=None, note=None, json=False, proof=False)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome("exec sleep 60")}), mock.patch.object(A, "SHOT_WAIT", 1), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(A.cmd_publish(o), 0)
        self.assertIn("Taking the page's picture for its tile (at most 1 s)…", err.getvalue())
        self.assertIn("No picture of it was taken, so its tile shows its title only. Why: the page was still busy after 1 s, "
                      "so Chrome was stopped: a script that never ends, or something that keeps loading.", out.getvalue())
        self.assertNotIn("no browser here", out.getvalue())
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.chrome("exec sleep 60")}), mock.patch.object(A, "SHOT_WAIT", 1):
            self.assertIn("still busy", self.publish(title="Busy page 2")["no_picture"])


class Links(Base):
    def test_escaped_html_a_comment_or_a_script_is_no_link(self):
        body = ('<pre>&lt;a href="/x/"&gt;link&lt;/a&gt; &lt;img src="gone.png"&gt;</pre><!-- <img src="/old.png"> -->'
                '<script>const a = \'<img src="/in-script.png">\'</script><img src="/real.png"><a href=\'missing.html\'>m</a>')
        w = self.publish(self.page(body=body), title="X")["warnings"]
        self.assertEqual([x.split(":")[0] for x in w], ["/real.png", "missing.html"], w)

    def test_an_escaped_attribute_is_read_as_the_browser_does(self):
        w = self.publish(self.page(body='<img src="a&amp;b.png">', **{"a&b.png": "x"}), title="X")["warnings"]
        self.assertEqual(w, [])

    def test_no_deprecation_warning_on_a_link_with_a_query(self):
        d = self.page(body='<img src="ok.png?x=1#y">', **{"ok.png": "x"})
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            self.assertEqual(A.link_warnings(d, ["index.html", "ok.png"]), [])


class ProofAgain(Base):
    def test_the_same_proof_published_again_is_its_new_version(self):
        a = self.publish(title="Fix login · Proof", task="SHOP-4", proof=True)
        b = self.publish(self.page("again", body="<h1>New numbers</h1>"), title="Fix login · Proof", task="SHOP-4", proof=True)
        self.assertEqual((b["id"], b["version"], b.get("again")), (a["id"], 2, True))
        self.assertEqual(len(self.listed()), 1)

    def test_from_the_same_folder_under_a_new_title_too(self):
        d = self.page("proof")
        a = self.publish(d, title="Fix login · Proof", task="SHOP-4", proof=True)
        b = self.publish(d, title="Fix login, done · Proof", task="SHOP-4", proof=True)
        self.assertEqual((b["id"], b["version"], b["title"]), (a["id"], 2, "Fix login, done · Proof"))

    def test_another_task_a_kept_proof_or_a_plain_page_stays_apart(self):
        a = self.publish(title="Fix login · Proof", task="SHOP-4", proof=True)
        self.assertNotEqual(self.publish(title="Fix login · Proof", task="SHOP-5", proof=True)["id"], a["id"])
        self.run_cmd(A.cmd_keep, id=a["id"])
        self.assertNotEqual(self.publish(title="Fix login · Proof", task="SHOP-4", proof=True)["id"], a["id"])
        p = self.publish(title="Coverage", task="SHOP-4")
        self.assertNotEqual(self.publish(title="Coverage", task="SHOP-4")["id"], p["id"], "a page that is no proof: as before")

    def test_decided_when_it_is_saved_not_before_the_picture(self):
        # a Keep while the picture is taken: the publish is a new proof, not a version of the kept page
        a = self.publish(title="Fix login · Proof", task="SHOP-4", proof=True)

        def keep_meanwhile(folder, say=None):
            self.run_cmd(A.cmd_keep, id=a["id"])
            return {}
        with mock.patch.object(A, "shoot", keep_meanwhile):
            b = self.publish(self.page("again"), title="Fix login · Proof", task="SHOP-4", proof=True)
        self.assertNotEqual(b["id"], a["id"])
        self.assertTrue(b["proof"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.store, "files"))), sorted([a["id"], b["id"]]))

    def test_two_first_publishes_at_once_make_one_proof(self):
        def another_meanwhile(folder, say=None):
            with mock.patch.object(A, "shoot", lambda f, say=None: {}):
                self.publish(self.page("other"), title="Fix login · Proof", task="SHOP-4", proof=True)
            return {}
        with mock.patch.object(A, "shoot", another_meanwhile):
            b = self.publish(title="Fix login · Proof", task="SHOP-4", proof=True)
        self.assertEqual((b["version"], len(self.listed())), (2, 1))
        self.assertEqual(os.listdir(os.path.join(self.store, "files")), [b["id"]], "the unused id's folder is gone")

    def test_it_says_so(self):
        self.publish(title="Fix login · Proof", task="SHOP-4", proof=True)
        o = types.SimpleNamespace(dir=self.page("again"), id=None, title="Fix login · Proof", folder=self.folder, task="SHOP-4",
                                  note=None, json=False, proof=True)
        out = io.StringIO()
        with redirect_stdout(out):
            A.cmd_publish(o)
        self.assertIn("v2: Fix login · Proof", out.getvalue())
        self.assertIn("SHOP-4 had this proof already, so this is its new version, not a second proof", out.getvalue())


class AnotherTasksProof(Base):
    def update_text(self, aid):
        o = types.SimpleNamespace(dir=self.page("next"), id=aid, title=None, folder=None, task=None, note=None, json=False, proof=False)
        out = io.StringIO()
        with redirect_stdout(out):
            A.cmd_publish(o)
        return out.getvalue()

    def test_updating_another_tasks_proof_says_how_to_make_it_yours(self):
        a = self.publish(title="Radar · Proof", task="SHOP-4", proof=True)
        self.who["task"] = "SHOP-9"
        said = self.update_text(a["id"])
        self.assertIn(f"It's the proof of SHOP-4: it shows on that task, not on yours (SHOP-9). To make it your proof too, "
                      f"name it when you say ready: shepherdr-task ready SHOP-9 … --proof {a['id']}.", said)

    def test_its_own_tasks_proof_reads_as_before(self):
        self.who["task"] = "SHOP-4"
        a = self.publish(title="Radar · Proof", proof=True)
        self.assertIn("It's the proof of SHOP-4: it shows on that task.\n", self.update_text(a["id"]))


class OldRecipes(Base):
    def test_a_recipe_folder_says_the_format_changed(self):
        d = os.path.join(self.dir, "recipe")
        os.makedirs(d)
        with open(os.path.join(d, "recipe.json"), "w") as f:
            json.dump({"blocks": [{"type": "code", "text": "x", "caption": "y"}]}, f)
        with self.assertRaisesRegex(A.Fail, "no index.html.*recipe.json is the old format: write what it shows as HTML"):
            self.publish(d, title="X")

    def test_the_session_note_asks_for_a_page_not_a_recipe(self):
        # inside Herdr (a terminal id), with no shepherdr-task on the PATH: its own note only
        r = subprocess.run(["sh", os.path.join(ROOT, "hooks", "session-note.sh")], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=30, env={"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin", "HC_TERMINAL_ID": "t1"})
        said = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("recipe", said)
        self.assertIn("write a web page (a folder with an index.html", said)


if __name__ == "__main__":
    unittest.main()
