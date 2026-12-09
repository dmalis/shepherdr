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
import shutil
import subprocess
import time
import types
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from test_shepherdr_artifact import A, Base, ROOT


class Picture(Base):
    # A stand-in Chrome that speaks the debugging pipe (fds 3 and 4, NUL-ended JSON), in the way MODE says:
    #   ok        answers everything, fires the load event, draws
    #   silent    never answers (Chrome up, nothing on the pipe: a hang before the page)
    #   stall     fetches the page on Page.navigate, then never answers
    #   load-first sends the load event just before navigate's answer, in the same write (ok sends it just after)
    #   no-load   draws, but never fires the load event (a page that keeps loading)
    #   no-draw   loads the page, never answers captureScreenshot
    #   dark-late draws the light picture, never answers the dark one
    # SAID goes to its stderr first. It logs its args and each colour scheme asked for to STARTS.
    FAKE = '''#!/usr/bin/env python3
import base64, json, os, struct, sys, time, urllib.request, zlib
MODE, SAID, STARTS = "__MODE__", "__SAID__", "__STARTS__"
with open(STARTS, "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if SAID:
    print(SAID, file=sys.stderr, flush=True)
def chunk(t, d):
    return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
PNG = base64.b64encode(b"\\x89PNG\\r\\n\\x1a\\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 800, 500, 8, 2, 0, 0, 0))
                       + chunk(b"IDAT", zlib.compress(b"\\0" * 10)) + chunk(b"IEND", b"")).decode()
url, scheme, buf, shots = "", "", b"", 0
def reply(m, result=None, event=None, first=False):
    # the answer and its event in one write, so they reach the reader in one read
    parts = [json.dumps({"id": m["id"], "result": result or {}, "sessionId": "S"})]
    if event:
        ev = json.dumps({"method": event, "params": {}, "sessionId": "S"})
        parts = [ev] + parts if first else parts + [ev]
    os.write(4, b"".join(x.encode() + b"\\0" for x in parts))
if MODE == "silent":
    time.sleep(60)
while True:
    data = os.read(3, 65536)
    if not data:
        break
    *done, buf = (buf + data).split(b"\\0")
    for raw in done:
        m = json.loads(raw)
        p = m.get("params", {})
        if m["method"] == "Target.createTarget":
            reply(m, {"targetId": "T"})
        elif m["method"] == "Target.attachToTarget":
            reply(m, {"sessionId": "S"})
        elif m["method"] == "Emulation.setEmulatedMedia":
            scheme = p["features"][0]["value"]
            with open(STARTS, "a") as f:
                f.write("scheme " + scheme + "\\n")
            reply(m)
        elif m["method"] == "Page.navigate":
            urllib.request.urlopen(p["url"]).read()
            if MODE != "stall":
                reply(m, event=None if MODE == "no-load" else "Page.loadEventFired", first=MODE == "load-first")
        elif m["method"] == "Page.captureScreenshot":
            shots += 1
            if MODE == "no-draw" or (MODE == "dark-late" and shots > 1):
                continue
            reply(m, {"data": PNG})
        else:
            reply(m)
'''

    def setUp(self):
        super().setUp()
        os.environ.pop(A.WALL, None)   # outside a task's sandbox unless a test says (Base's patch puts it back)

    def chrome(self, body):
        """A stand-in Chrome that is a shell script: logs each start (its args), then runs body (sh)."""
        p = os.path.join(self.dir, "chrome")
        self.starts = os.path.join(self.dir, "starts")
        with open(p, "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {self.starts}\n{body}\n')
        os.chmod(p, 0o755)
        return p

    def pipe_chrome(self, mode, said=""):
        """A stand-in Chrome that speaks the debugging pipe, in the way `mode` says (FAKE)."""
        p = os.path.join(self.dir, "chrome")
        self.starts = os.path.join(self.dir, "starts")
        with open(p, "w") as f:
            f.write(self.FAKE.replace("__MODE__", mode).replace("__SAID__", said).replace("__STARTS__", self.starts))
        os.chmod(p, 0o755)
        return p

    def started(self):
        with open(self.starts) as f:
            return f.read().splitlines()

    def shoot(self, chrome, folder=None, wait=1, load=0.2, **env):
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": chrome, **env}), mock.patch.object(A, "SHOT_WAIT", wait), \
                mock.patch.object(A, "LOAD_WAIT", load):
            t = time.time()
            shots = A.shoot(folder or self.page())
            self.took = time.time() - t
        self.addCleanup(shutil.rmtree, shots.get("dir", ""), ignore_errors=True)
        return shots

    def test_a_static_page_gets_both_pictures_in_seconds_from_one_chrome(self):
        """dmalis/shepherdr#1167: on a Mac Chrome's one-shot `--screenshot` never finished; the pictures come over its
        debugging pipe, light then dark, from one Chrome, with its sandbox on."""
        shots = self.shoot(self.pipe_chrome("ok"), wait=10)
        self.assertNotIn("why", shots)
        self.assertEqual(A.png_size(shots[A.THUMB]), (800, 500))
        self.assertTrue(A.png_size(shots[A.THUMB_DARK])[0])
        self.assertLess(self.took, 4)
        starts = self.started()
        self.assertEqual(len([x for x in starts if not x.startswith("scheme")]), 1, "one Chrome for both pictures")
        self.assertEqual([x for x in starts if x.startswith("scheme")], ["scheme light", "scheme dark"])
        self.assertIn("--remote-debugging-pipe", starts[0])
        self.assertFalse(any("--no-sandbox" in x or "--screenshot" in x for x in starts))

    def test_a_load_that_already_finished_costs_no_wait_in_either_message_order(self):
        """The load event can reach us just before or just after navigate's answer, even in one read: both count, at the
        production wait of LOAD_WAIT (5 s) a static page must never spend it."""
        for mode in ("ok", "load-first"):
            shots = self.shoot(self.pipe_chrome(mode), wait=20, load=A.LOAD_WAIT)
            self.assertNotIn("why", shots)
            self.assertIn(A.THUMB_DARK, shots)
            self.assertLess(self.took, 3, mode)

    def test_a_page_that_keeps_loading_still_gets_its_picture(self):
        shots = self.shoot(self.pipe_chrome("no-load"), wait=10)
        self.assertNotIn("why", shots)
        self.assertIn(A.THUMB, shots)
        self.assertLess(self.took, 5)

    def test_a_dark_picture_that_never_comes_leaves_the_light_one_and_says_why(self):
        shots = self.shoot(self.pipe_chrome("dark-late"), wait=2)
        self.assertIn(A.THUMB, shots)
        self.assertNotIn(A.THUMB_DARK, shots)
        self.assertNotIn("why", shots, "the tile has its picture: only the dark one is missing")
        self.assertIn("Chrome had the page but drew nothing in 2 s", shots["why_dark"])

    def test_a_chrome_that_never_answers_says_it_hung_before_the_page(self):
        """A hang that is not the page says what was seen, and "cause unknown" when that is all: never "a script that
        never ends" (#1167)."""
        shots = self.shoot(self.pipe_chrome("silent"))
        self.assertLess(self.took, 4, "one deadline, never another try after it (#393 waited 90 s)")
        self.assertNotIn(A.THUMB, shots)
        self.assertEqual(shots["why"], "Chrome never asked for the page in 1 s, so it was stopped: it hung before the page, which isn't "
                                       "the cause: cause unknown; Chrome said nothing")
        self.assertNotIn("script that never ends", shots["why"])
        self.assertEqual(len(self.started()), 1)
        self.assertFalse(any("--no-sandbox" in x for x in self.started()))

    def test_a_hung_chrome_names_what_it_said(self):
        why = self.shoot(self.pipe_chrome("silent", "Keychain Access wants a password"))["why"]
        self.assertIn("it mentioned the keychain, so a keychain prompt may be holding it", why)
        self.assertNotIn("cause unknown", why)
        why = self.shoot(self.pipe_chrome("silent", "ERROR:cv_display_link_mac.mm:195] CVDisplayLinkCreateWithCGDisplay failed"))["why"]
        self.assertIn("it logged that it found no display to draw on", why)
        why = self.shoot(self.pipe_chrome("silent", "First Run setup is waiting"))["why"]
        self.assertIn("it mentioned a first run, so a first-run prompt may be holding it", why)
        why = self.shoot(self.pipe_chrome("silent", "ERROR: something odd happened"))["why"]
        self.assertIn("cause unknown; Chrome's last words: ERROR: something odd happened", why)

    def test_a_chrome_that_stalls_after_the_page_was_fetched_says_so(self):
        why = self.shoot(self.pipe_chrome("stall"))["why"]
        self.assertIn("Chrome fetched 1 file of the page, then stopped answering for 1 s, so it was stopped", why)
        self.assertNotIn("script that never ends", why)

    def test_a_page_that_loaded_but_was_never_drawn_names_its_script_only_when_it_has_one(self):
        why = self.shoot(self.pipe_chrome("no-draw"))["why"]
        self.assertEqual(why, "Chrome had the page but drew nothing in 1 s, so it was stopped: the page has no script; "
                              "cause unknown; Chrome said nothing")
        busy = self.page("busy", body="<script>for(;;){}</script>")
        why = self.shoot(self.pipe_chrome("no-draw"), busy)["why"]
        self.assertEqual(why, "Chrome had the page but drew nothing in 1 s, so it was stopped: the page runs a script, "
                              "which may never end (not proven); cause unknown; Chrome said nothing")
        # a clue Chrome gave outranks the guess at the page's script
        why = self.shoot(self.pipe_chrome("no-draw", "Keychain Access wants a password"), busy)["why"]
        self.assertNotIn("script", why)
        self.assertNotIn("cause unknown", why)
        self.assertIn("a keychain prompt may be holding it", why)

    def test_a_chrome_that_ends_at_once_keeps_its_sandbox_and_says_why(self):
        """Layer 4b: the page's picture is never taken with Chrome's sandbox off, a page an agent wrote being what it
        draws; a machine that refuses the sandbox gets no picture, and the reason."""
        shots = self.shoot(self.chrome("exit 3"))
        self.assertEqual(shots["why"], "Chrome drew nothing (it ended with exit 3)")
        self.assertEqual(len(self.started()), 1)
        self.assertFalse(any("--no-sandbox" in x for x in self.started()))

    def test_inside_the_wall_a_chrome_that_cant_sandbox_itself_says_so(self):
        """#1175, dmalis/shepherdr#1167: inside a task's sandbox on Linux, Chrome ends at once for want of its own sandbox:
        the reason is the wall, never the page, and the picture still keeps Chrome's sandbox on."""
        fatal = 'echo "FATAL:zygote_host_impl_linux.cc No usable sandbox!" >&2; exit 134'
        shots = self.shoot(self.chrome(fatal), **{A.WALL: "bwrap"})
        self.assertEqual(shots["why"], A.NESTED)
        self.assertIn("can't start its own sandbox inside this task's sandbox", shots["why"])
        self.assertFalse(any("--no-sandbox" in x for x in self.started()))
        # outside the wall the same end is Chrome's own, and so is any other end inside it
        self.assertEqual(self.shoot(self.chrome(fatal))["why"], "Chrome drew nothing (it ended with exit 134)")
        self.assertEqual(self.shoot(self.chrome("exit 3"), **{A.WALL: "bwrap"})["why"], "Chrome drew nothing (it ended with exit 3)")

    def test_inside_a_macs_wall_a_hang_is_still_tried_and_the_wall_is_only_a_possibility(self):
        """dmalis/shepherdr#1167: inside a Mac's task sandbox Chrome is still tried (a cause unproven on a device never
        stops it); the hang names what was seen, and the sandbox as a possibility, not as the cause."""
        shots = self.shoot(self.pipe_chrome("silent"), **{A.WALL: "sandbox-exec"})
        self.assertEqual(len(self.started()), 1)
        self.assertIn("Chrome never asked for the page in 1 s", shots["why"])
        self.assertIn("inside this task's sandbox on a Mac, Chrome may not be able to start its own helpers (not proven)", shots["why"])
        self.assertNotIn("most likely", shots["why"])
        self.assertIn("cause unknown; Chrome said nothing", shots["why"], "an unproven possibility never takes the place of 'unknown'")
        why = self.shoot(self.pipe_chrome("silent", "Keychain Access wants a password"), **{A.WALL: "sandbox-exec"})["why"]
        self.assertIn("a keychain prompt may be holding it", why)
        self.assertNotIn("cause unknown", why)
        why = self.shoot(self.pipe_chrome("silent", "ERROR: odd"), **{A.WALL: "sandbox-exec"})["why"]
        self.assertIn("cause unknown; Chrome's last words: ERROR: odd", why)
        self.assertEqual(self.shoot(self.chrome("exit 3"), **{A.WALL: "sandbox-exec"})["why"], "Chrome drew nothing (it ended with exit 3)")

    def test_no_browser_is_said_as_no_browser(self):
        self.assertEqual(A.shoot(self.page()), {"why": "no browser here"})

    def test_publish_says_the_picture_is_under_way_and_why_there_is_none(self):
        o = types.SimpleNamespace(dir=self.page(), id=None, title="Busy page", folder=self.folder, task=None, note=None, json=False, proof=False)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.pipe_chrome("silent")}), mock.patch.object(A, "SHOT_WAIT", 1), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(A.cmd_publish(o), 0)
        self.assertIn("Taking the page's picture for its tile (at most 1 s)…", err.getvalue())
        self.assertIn("No picture of it was taken, so its tile shows its title only. Why: Chrome never asked for the page in 1 s, "
                      "so it was stopped: it hung before the page, which isn't the cause: cause unknown; Chrome said nothing.", out.getvalue())
        self.assertNotIn("no browser here", out.getvalue())
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.pipe_chrome("silent")}), mock.patch.object(A, "SHOT_WAIT", 1):
            self.assertIn("never asked for the page", self.publish(title="Busy page 2")["no_picture"])

    def test_publish_says_when_only_the_dark_picture_is_missing(self):
        o = types.SimpleNamespace(dir=self.page(), id=None, title="Half page", folder=self.folder, task=None, note=None, json=False, proof=False)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.pipe_chrome("dark-late")}), mock.patch.object(A, "SHOT_WAIT", 2), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(A.cmd_publish(o), 0)
        self.assertIn("Only its light picture was taken, not its dark one. Why: Chrome had the page but drew nothing in 2 s", out.getvalue())
        self.assertNotIn("No picture of it was taken", out.getvalue())
        with mock.patch.dict(os.environ, {"SHEPHERDR_ARTIFACT_CHROME": self.pipe_chrome("dark-late")}), mock.patch.object(A, "SHOT_WAIT", 2):
            made = self.publish(title="Half page 2")
        self.assertIn("drew nothing", made["no_dark_picture"])
        self.assertNotIn("no_picture", made)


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
