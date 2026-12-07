"""The review ledger: reviewers, their rounds and what each carries."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shlex
import subprocess
import sys
import tempfile
import types
import time
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
from task_kit import CLAUDE_ADD_DIR_SCREEN, CODEX_TRUST_SCREEN, Store


class ReviewAsAHelperAgent(unittest.TestCase):
    """SHEP-54: workers run their review as an interactive hc child people see, never headless; an
    unedited earlier worker or reviewer template gets today's words."""

    def test_the_words(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import templates
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        for words in (templates.WORKER_MD, worker):
            self.assertIn("--label shepherdr.role=reviewer", words)
            self.assertIn("shepherdr.task=$SHEPHERDR_BROWSER_TASK", words)
            self.assertIn("codex --no-daemon --sandbox read-only", words)
            self.assertIn("claude --permission-mode dontAsk", words)
            self.assertNotIn("permission-mode plan", words)  # #1181
            # layer 6 (#830): what wait-for says decides, never turn 0: run it again while it says working; only a start
            # screen (#1191) or a stop needs a look
            self.assertIn("again on a timeout while it says working or starting; only when it says start screen or "
                          "stopped, `hc read <its name>` to see why:", words)
            self.assertNotIn("turn 0 after a timeout", words)
            self.assertIn('"Your reviewer is waiting on a startup screen; answer it in its terminal"', words)
            self.assertNotIn("`hc keys <its name> enter`", words)
            self.assertIn("exactly as the Reviewer line gives it", words)
            self.assertNotIn("< /dev/null", words)
        # #446, #444: a worker that waited with hc wait itself got idle at turn 0 back while its reviewer worked (the
        # brief's own words win over its Settings line, which named wait-for): the shipped template, the built-in
        # words and any template still saying the old words (main's shipped one, an edited one) name wait-for
        # #584: the shipped template says the wait made from wait_words, as the built-in does; nothing rewrites a
        # template at a task's start for it (an untouched installed one is updated by the installer's hash check)
        from shepherdr_task.wait_words import worker_rule
        self.assertIn(worker_rule(), worker)
        w562 = worker.replace(worker_rule(), templates.FOREGROUND_RULE)   # the shipped wait sentence as #562 left it
        self.assertNotEqual(w562, worker)
        for words in (templates.WORKER_MD, worker):
            self.assertIn("Wait for it with `shepherdr-task wait-for <its name> --timeout 540` in the foreground, again on "
                          "each exit 3 until it says done (", words)
        for words in (templates.WORKER_MD, worker, w562):
            self.assertNotIn("--timeout 600", words)
            self.assertNotIn("`hc wait <its name>", words)
        self.assertIn(templates.WAIT_OLD, templates.WORKER_MD_BEFORE_WAITFOR)
        old_shipped = w562.replace(templates.FOREGROUND_RULE, templates.WAIT_OLD)
        self.assertNotEqual(old_shipped, w562)
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, mock.patch.object(templates, "TEMPLATES", d):
            self.assertEqual(templates.instructions("worker"), templates.WORKER_MD.strip())  # none yet: the built-in
            for body, want in ((old_shipped, w562), (templates.WORKER_MD_BEFORE_WAITFOR, templates.WORKER_MD),
                               (w562.replace(templates.FOREGROUND_RULE, templates.WAIT_RULE), w562),  # #562: 600 s
                               (templates.WORKER_MD_BEFORE_FOREGROUND, templates.WORKER_MD),
                               (templates.WORKER_MD_BEFORE_ONE, templates.WORKER_MD_BEFORE_ONE),   # #584: no start-time rewrite
                               (w562, w562),   # #584: a #562 template is left as it is
                               (worker, worker),   # today's shipped one, as the installer copies it
                               ("My own words.\n" + old_shipped, "My own words.\n" + w562)):
                with open(os.path.join(d, "worker.md"), "w") as f:
                    f.write(templates.TEMPLATE_HEADS["worker"] + body)
                self.assertEqual(templates.instructions("worker"), want.strip())
                with open(os.path.join(d, "worker.md")) as f:
                    self.assertNotIn("`hc wait <its name>", f.read())  # written back: hc templates shows the same
        self.assertIn(templates.WORKER_MD_BEFORE_STARTUP, templates.OLD_WORKERS)
        self.assertIn(templates.WORKER_MD_BEFORE_SUBAGENTS, templates.OLD_WORKERS)
        self.assertIn(templates.WORKER_MD_BEFORE_COMMAND, templates.OLD_WORKERS)
        self.assertIn(templates.WORKER_MD_BEFORE_WAIT, templates.OLD_WORKERS)
        self.assertIn(templates.WORKER_MD_BEFORE_TURN0, templates.OLD_WORKERS)
        with open(os.path.join(ROOT, "templates", "reviewer.md")) as f:
            self.assertIn(templates.REVIEWER_MD.strip(), f.read())

    def test_an_unedited_old_reviewer_gets_todays(self):
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import templates
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "reviewer.md"), "w") as f:
            f.write(templates.TEMPLATE_HEADS["reviewer"] + templates.REVIEWER_MD_BEFORE_SUBAGENT)
        with mock.patch.object(templates, "TEMPLATES", d):
            self.assertEqual(templates.instructions("reviewer"), templates.REVIEWER_MD.strip())
            with open(os.path.join(d, "reviewer.md"), "w") as f:
                f.write(templates.TEMPLATE_HEADS["reviewer"] + "My own words.")
            self.assertEqual(templates.instructions("reviewer"), "My own words.")

    def test_a_reviewer_from_before_the_explicit_flag_gets_it(self):
        """dmalis/shepherdr#1173: an item is named for what the change does (ban risk as `ban risk: <what>`): today's
        reviewer says so; one from before gets it, unedited whole, and edited in place with the rest of it kept."""
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import templates
        self.assertIn("ban risk: <what in this change does it>", templates.REVIEWER_MD)
        self.assertNotIn("ban risk: <what", templates.REVIEWER_MD_BEFORE_FLAG)
        d = tempfile.mkdtemp()
        with mock.patch.object(templates, "TEMPLATES", d):
            for body, want in ((templates.REVIEWER_MD_BEFORE_FLAG, templates.REVIEWER_MD.strip()),
                               ("My own line.\n" + templates.REVIEWER_MD_BEFORE_FLAG,
                                ("My own line.\n" + templates.REVIEWER_MD).strip())):
                with open(os.path.join(d, "reviewer.md"), "w") as f:
                    f.write(templates.TEMPLATE_HEADS["reviewer"] + body)
                self.assertEqual(templates.instructions("reviewer"), want)

    def test_the_reviewer_says_which_checks_its_sandbox_cant_run(self):
        """#840: a page can't be published and doctor can't reach the service in Codex's read-only sandbox."""
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import templates
        with open(os.path.join(ROOT, "templates", "reviewer.md")) as f:
            words = f.read()
        for w in (words, templates.REVIEWER_MD):
            # dmalis/shepherdr#252 reworded it: a sandbox that runs checks still lists what it refuses
            self.assertIn("`shepherdr-artifact publish` writing its page", w)
            self.assertIn("Not run in my sandbox:", w)
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "reviewer.md"), "w") as f:
            f.write(templates.TEMPLATE_HEADS["reviewer"] + templates.REVIEWER_MD_BEFORE_SANDBOX)
        with mock.patch.object(templates, "TEMPLATES", d):
            self.assertEqual(templates.instructions("reviewer"), templates.REVIEWER_MD.strip())


class ReviewerLine(unittest.TestCase):
    """#745: the brief's Reviewer line gives the reviewer's whole command (Codex's on its own app
    server, --no-daemon), and a CLI the sign-in check says is signed out here never reviews: the
    task's own CLI does, and the line says how to bring the other back."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import settings, takeover
        self.settings = settings
        d = tempfile.mkdtemp()
        self.checks = os.path.join(d, "cli-check.json")
        with open(os.path.join(d, "settings.json"), "w") as f:
            json.dump({"everywhere": {"tasks": {"review_rounds": 2}}}, f)
        for p in (mock.patch.object(settings, "SETTINGS", os.path.join(d, "settings.json")),
                  mock.patch.object(takeover, "CLI_CHECK", self.checks),
                  mock.patch.object(settings.shutil, "which", lambda name: f"/usr/bin/{name}")):
            p.start()
            self.addCleanup(p.stop)

    def line(self, codex, **own):
        with open(self.checks, "w") as f:
            json.dump({"machines": {"": {"claude": "ready", "codex": codex}}}, f)
        t = {"id": 1, "title": "x", "mode": "worktree", **own}
        s = Store([t])
        from shepherdr_task import task_tmp
        task_tmp.ensure(s, t)  # a start's brief makes its temp folder first (launch.brief(), dmalis/shepherdr#216)
        return next(x for x in self.settings.task_settings(s, t, argv=["claude"]) if x["label"] == "Reviewer")

    def test_codex_runs_on_its_own_server(self):
        r = self.line("ready")
        self.assertEqual(r["value"]["agent"], "codex")
        # dmalis/shepherdr#250: read-only but for its task's own temp folder
        self.assertIn("codex --no-daemon -c 'permissions.shepherdr-reviewer.filesystem={\":root\"=\"read\",", r["value"]["command"])
        self.assertIn("=\"write\"}' -c 'default_permissions=\"shepherdr-reviewer\"' --ask-for-approval never", r["value"]["command"])
        self.assertIn("(the other CLI); start it as `env ${TMPDIR:+", r["text"])
        self.assertIn(" codex --no-daemon -c 'permissions.shepherdr-reviewer.", r["text"])

    def test_a_switch_that_did_not_apply_says_so(self):
        """dmalis/shepherdr#601: every Reviewer that didn't take effect gives one notice naming the switch, what was
        asked, what runs instead (or that nothing can) and why; the brief keeps it for the task page and What applies
        here. Only the sign-in check's word and the CLI lookup are read."""
        from unittest import mock
        # signed out: the other CLI by default, or Codex chosen for this task; the task's own CLI reviews
        self.assertEqual(self.line("signed-out")["notice"], "Reviewer: asked for the other CLI (Codex), runs on Claude Code "
                         "instead, because Codex isn't signed in here.")
        self.assertEqual(self.line("signed-out", reviewer="codex")["notice"], "Reviewer: asked for Codex, runs on Claude Code "
                         "instead, because Codex isn't signed in here.")
        # too old for Shepherdr
        with mock.patch.object(self.settings, "codex_too_old", lambda: "codex-cli 0.1 at /usr/bin/codex"):
            r = self.line("ready", reviewer="codex")
        self.assertEqual(r["value"]["agent"], "claude")
        self.assertEqual(r["notice"], "Reviewer: asked for Codex, runs on Claude Code instead, because the Codex here is "
                         "too old for Shepherdr and needs an update.")
        # chosen but not installed (the sign-in check's "missing", and not found now): no other CLI takes over, and its
        # review can't start, said before it tries
        gone = lambda name: None if name == "codex" else f"/usr/bin/{name}"
        with mock.patch.object(self.settings.shutil, "which", gone), mock.patch.object(self.settings, "cli_path", gone):
            r = self.line("missing", reviewer="codex")
            self.assertEqual(r["value"]["agent"], "codex")
            self.assertEqual(r["notice"], "Reviewer: asked for Codex, but its review can't start, because Codex isn't "
                             "installed here.")
            self.assertIn("(not installed here: Codex can't start until the person installs it", r["text"])
            # the brief keeps it for the task page (brief_reviewer_fallback, the service's reviewerNotice)
            t = {"id": 1, "title": "x", "mode": "worktree", "reviewer": "codex"}
            with mock.patch.object(__import__("shepherdr_task.sandbox", fromlist=["check"]), "check", return_value=None):
                self.settings.settings_block(Store([t]), t, argv=["claude"], live=True)
            self.assertEqual(t["brief_reviewer_fallback"]["notice"], r["notice"])
            # by default the other CLI, else the task's own: with none other here that is the default as it says, no notice
            r = self.line("missing")
            self.assertEqual(r["value"]["agent"], "claude")
            self.assertNotIn("notice", r)
            self.assertIn("(your own CLI: no other is installed)", r["text"])
        # nothing to say when it applies, or the check can't tell
        self.assertNotIn("notice", self.line("ready"))
        self.assertNotIn("notice", self.line(None, reviewer="codex"))

    def test_the_reviewer_kept_and_its_notice_agree(self):
        """dmalis/shepherdr#601: the brief keeps the reviewer every round starts (review_records.brief_words, from the
        last periodic check) just before its live Settings block: the live answer sets both, so they name one CLI."""
        from unittest import mock
        box = mock.patch.object(__import__("shepherdr_task.sandbox", fromlist=["check"]), "check", return_value=None)
        self.line("ready")   # the periodic check: Codex ready
        t = {"id": 1, "title": "x", "mode": "worktree", "review_reviewer": {"agent": "codex", "command": "codex --no-daemon"}}
        with mock.patch.object(self.settings, "codex_login_now", lambda: (False, "")), box:
            self.settings.settings_block(Store([t]), t, argv=["claude"], live=True)
        self.assertEqual(t["review_reviewer"]["agent"], "claude")
        self.assertIn("claude --permission-mode dontAsk", t["review_reviewer"]["command"])
        self.assertIn("runs on Claude Code instead", t["brief_reviewer_fallback"]["notice"])
        self.line("signed-out")   # the other way: the periodic check says signed out, Codex says signed in now
        t = {"id": 1, "title": "x", "mode": "worktree", "review_reviewer": {"agent": "claude", "command": "claude"},
             "brief_reviewer_fallback": {"label": "Reviewer", "notice": "old"}}
        with mock.patch.object(self.settings, "codex_login_now", lambda: (True, "")), box:
            self.settings.settings_block(Store([t]), t, argv=["claude"], live=True)
        self.assertEqual(t["review_reviewer"]["agent"], "codex")
        self.assertNotIn("brief_reviewer_fallback", t)

    def test_a_cant_start_notice_ends_once_that_reviewer_ran(self):
        """dmalis/shepherdr#601: "its review can't start" is dropped once that CLI records a round (installed since);
        a notice that another CLI reviews instead stays: that is what ran."""
        from unittest import mock
        gone = lambda name: None if name == "codex" else f"/usr/bin/{name}"
        t = {"id": 1, "title": "x", "mode": "worktree", "reviewer": "codex"}
        with mock.patch.object(self.settings.shutil, "which", gone), mock.patch.object(self.settings, "cli_path", gone), \
                mock.patch.object(__import__("shepherdr_task.sandbox", fromlist=["check"]), "check", return_value=None):
            self.line("missing")
            self.settings.settings_block(Store([t]), t, argv=["claude"], live=True)
        self.assertTrue(t["brief_reviewer_fallback"]["cant_start"])
        self.settings.reviewer_ran(t, "claude")
        self.assertIn("brief_reviewer_fallback", t)
        self.settings.reviewer_ran(t, "codex")
        self.assertNotIn("brief_reviewer_fallback", t)
        fell = {"brief_reviewer_fallback": {"value": {"agent": "claude"}, "notice": "Reviewer: asked for Codex, runs on Claude Code instead"}}
        self.settings.reviewer_ran(fell, "claude")
        self.assertIn("brief_reviewer_fallback", fell)
        # the seam: Herdr's own round record calls it with the reviewer it started
        with open(os.path.join(BIN, "shepherdr_task", "review_records.py")) as f:
            self.assertIn('reviewer_ran(t, row.get("agent"))', f.read())

    def test_signed_out_codex_never_reviews(self):
        r = self.line("signed-out")
        self.assertEqual(r["value"]["agent"], "claude")
        self.assertIn("claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config", r["value"]["command"])
        self.assertIn("Codex isn't signed in here", r["text"])
        self.assertIn("`codex login`", r["text"])

    def test_an_unknown_check_keeps_codex(self):
        self.assertEqual(self.line(None)["value"]["agent"], "codex")

    def test_reviewer_service_tier_reaches_its_command(self):
        import shlex
        self.line("ready")
        task = {"id": 1, "title": "Check service tiers", "mode": "worktree"}
        self.settings.set_task(task, "reviewer.speed", "ultra-fast")
        self.settings.set_task(task, "speed", "standard")
        lines = {x["label"]: x for x in self.settings.task_settings(Store([task]), task)}
        self.assertEqual(lines["Agent"]["value"]["speed"], "regular")
        self.assertEqual(lines["Reviewer"]["value"]["speed"], "ultrafast")
        self.assertIn('service_tier="ultrafast"', shlex.split(lines["Reviewer"]["value"]["command"]))
        self.assertEqual(self.settings.tier_args("claude", True), ["--settings", '{"fastMode": true}'])
        self.assertIn('service_tier="default"', shlex.split(self.settings.reviewer_command("codex", fast=False)))

    def test_codex_asked_now_for_a_brief(self):
        """The brief checks now and show repeats the fallback without calling Codex again."""
        from unittest import mock
        with open(self.checks, "w") as f:
            json.dump({"machines": {"": {"claude": "ready", "codex": None}}}, f)
        t = {"id": 1, "title": "x", "mode": "worktree"}
        said = "Error: premature end of input at line 10 column 46"
        with mock.patch.object(self.settings, "codex_login_now", lambda: (False, said)), \
                mock.patch.object(__import__("shepherdr_task.sandbox", fromlist=["check"]), "check", return_value=None):
            block = self.settings.settings_block(Store([t]), t, argv=["claude"], live=True)
            shown = next(x for x in self.settings.task_settings(Store([t]), t, argv=["claude"]) if x["label"] == "Reviewer")
        self.assertIn("Codex sign-in could not be confirmed", block)
        self.assertNotIn(said, block)
        self.assertEqual(shown["value"]["agent"], "claude")
        self.assertEqual(shown["notice"], "Reviewer: asked for the other CLI (Codex), runs on Claude Code instead, because "
                         "Shepherdr couldn't confirm Codex sign-in here.")
        self.line("signed-out")
        with mock.patch.object(self.settings, "codex_login_now", lambda: (True, "")):
            r = next(x for x in self.settings.task_settings(Store([t]), t, argv=["claude"], live=True) if x["label"] == "Reviewer")
        self.assertEqual(r["value"]["agent"], "codex")

    def test_codex_login_now_reads_its_answer(self):
        """codex login status's own words: logged in, not logged in, or an error (also not signed in)."""
        from unittest import mock
        d = tempfile.mkdtemp()
        codex = os.path.join(d, "codex")
        for out, want in (("Logged in using ChatGPT", True), ("API key configured - example", True), ("Not logged in", False),
                          ("Error: premature end of input at line 10 column 46", False)):
            with open(codex, "w") as f:
                f.write(f"#!/bin/sh\necho '{out}' >&2\nexit 1\n" if want is False else f"#!/bin/sh\necho '{out}'\n")
            os.chmod(codex, 0o755)
            with mock.patch.dict(os.environ, {"PATH": d + ":" + os.environ["PATH"]}), \
                    mock.patch.object(self.settings.shutil, "which", lambda name: codex):
                ok, said = self.settings.codex_login_now()
            self.assertEqual(ok, want, out)
            self.assertEqual(said, "Sign-in status could not be confirmed." if out.startswith("Error") else "")

    def test_periodic_check_only_keeps_the_status_words(self):
        import subprocess
        from shepherdr_task import takeover
        with tempfile.TemporaryDirectory() as path:
            codex = os.path.join(path, "codex")
            with open(codex, "w") as f:
                f.write("#!/bin/sh\n[ \"$*\" = 'login status' ] && echo 'API key configured - example' >&2\n")
            os.chmod(codex, 0o755)
            out = subprocess.check_output(["sh", "-c", takeover.CHECK], text=True, env={**os.environ, "PATH": path + ":/usr/bin:/bin"})
        self.assertIn("codex=API key configured\n", out.replace(" \n", "\n"))
        self.assertNotIn("example", out)
        self.assertEqual(takeover.cli_state("API key configured"), "ready")

    def test_a_codex_reviewer_model_is_passed_as_picked(self):
        """Shepherdr no longer asks Codex's App Server which models an account has: a picked reviewer model goes to
        Codex as it is, and Codex itself says if the account can't use it."""
        from types import SimpleNamespace
        args = lambda **k: SimpleNamespace(**{"agent": None, "model": None, "effort": None, "reviewer": None,
                                              "reviewer_model": None, "reviewer_effort": None, "set": None, **k})
        t = {}
        self.settings.set_opts(t, args(reviewer_model="gpt-6.1-sol"))
        self.assertEqual(t["reviewer_model"], "gpt-6.1-sol")
        self.assertFalse(hasattr(self.settings, "codex_lacks"))
        with open(self.checks, "w") as f:
            json.dump({"machines": {"": {"claude": "ready", "codex": "ready"}}}, f)
        t = {"id": 1, "title": "x", "mode": "worktree", "reviewer": "codex", "reviewer_model": "gpt-6.1-sol"}
        r = next(x for x in self.settings.task_settings(Store([t]), t, argv=["codex"], live=True) if x["label"] == "Reviewer")
        self.assertIn("-m gpt-6.1-sol", r["value"]["command"])

    def test_codex_reviewer_leaves_project_trust_to_the_person(self):
        import shlex
        argv = shlex.split(self.settings.reviewer_command("codex", folder="/untrusted/worktree"))
        self.assertFalse(any(arg.startswith(("projects=", "hooks.state=")) for arg in argv))
        self.assertIn("--disable hooks", shlex.join(argv))


class SeveralReviewers(unittest.TestCase):
    """Several reviewers per task (Settings' reviewer.agents, a task's --set reviewer=claude,codex): each gets its own
    line with its command, run in parallel with the first; a CLI that can't review here is left out and said; one
    reviewer stays as before."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import settings, takeover
        self.settings = settings
        d = tempfile.mkdtemp()
        self.file = os.path.join(d, "settings.json")
        self.checks = os.path.join(d, "cli-check.json")
        with open(self.checks, "w") as f:
            json.dump({"machines": {"": {"claude": "ready", "codex": "ready"}}}, f)
        for p in (mock.patch.object(settings, "SETTINGS", self.file),
                  mock.patch.object(takeover, "CLI_CHECK", self.checks),
                  mock.patch.object(settings, "codex_too_old", lambda: None),
                  mock.patch.object(settings.shutil, "which", lambda name: f"/usr/bin/{name}")):
            p.start()
            self.addCleanup(p.stop)

    def lines(self, reviewer, t=None, argv=("claude",)):
        with open(self.file, "w") as f:
            json.dump({"everywhere": {"tasks": {"review_rounds": 2}, "reviewer": reviewer}}, f)
        t = t or {"id": 1, "title": "x", "mode": "worktree"}
        return [x for x in self.settings.task_settings(Store([t]), t, argv=list(argv)) if x["label"].startswith("Reviewer")]

    def test_both_from_settings(self):
        rs = self.lines({"agent": "codex", "model": "gpt-6.1-sol", "agents": ["claude", "codex"]})
        self.assertEqual([x["label"] for x in rs], ["Reviewer", "Reviewer 2"])
        self.assertEqual([x["value"]["agent"] for x in rs], ["claude", "codex"])
        self.assertTrue(rs[0]["value"]["command"].startswith("env "))
        self.assertIn("claude --permission-mode dontAsk", rs[0]["value"]["command"])
        # the pick's model goes to the reviewer on its CLI only
        self.assertNotIn("gpt-6.1-sol", rs[0]["value"]["command"])
        self.assertIn("-m gpt-6.1-sol", rs[1]["value"]["command"])
        self.assertIn("in parallel", rs[1]["text"])
        self.assertIn("a round passes only when every reviewer finds nothing at or above Must fix", rs[1]["text"])

    def test_one_reviewer_as_before(self):
        for reviewer in ({}, {"agent": "codex"}, {"agent": "codex", "agents": ["codex"]}, {"agents": []}):
            rs = self.lines(reviewer)
            self.assertEqual([(x["label"], x["value"]["agent"]) for x in rs], [("Reviewer", "codex")], reviewer)

    def test_a_task_sets_its_own(self):
        t = {"id": 1, "title": "x", "mode": "worktree"}
        self.settings.set_task(t, "reviewer", "codex,claude")
        rs = self.lines({}, t)
        self.assertEqual([x["value"]["agent"] for x in rs], ["codex", "claude"])
        self.assertEqual(rs[0]["by"], "task")
        # one again: the task's one wins over Settings' two
        self.settings.set_task(t, "reviewer", "claude")
        self.assertEqual([x["value"]["agent"] for x in self.lines({"agents": ["claude", "codex"]}, t)], ["claude"])

    def test_a_cli_that_cant_review_is_left_out_and_said(self):
        with open(self.checks, "w") as f:
            json.dump({"machines": {"": {"claude": "ready", "codex": "signed-out"}}}, f)
        rs = self.lines({"agents": ["claude", "codex"]})
        self.assertEqual([x["value"]["agent"] for x in rs], ["claude"])
        self.assertIn("Codex can't review because it isn't signed in here.", rs[0]["notice"])

    def test_the_block_names_both(self):
        from unittest import mock
        with open(self.file, "w") as f:
            json.dump({"everywhere": {"tasks": {"review_rounds": 2}, "reviewer": {"agents": ["claude", "codex"]}}}, f)
        t = {"id": 1, "title": "x", "mode": "worktree"}
        with mock.patch.object(__import__("shepherdr_task.sandbox", fromlist=["check"]), "check", return_value=None):
            block = self.settings.settings_block(Store([t]), t, argv=["claude"])
        self.assertIn("\n- Reviewer: claude", block)
        self.assertIn("\n- Reviewer 2: codex", block)


class ReviewerFlags(unittest.TestCase):
    """#803: add/edit's --reviewer-model and --reviewer-effort set the task's reviewer, as --set does."""

    def test_the_flags_set_the_reviewer(self):
        import argparse
        sys.path.insert(0, BIN)
        from shepherdr_task.settings import set_opts
        t = {}
        set_opts(t, argparse.Namespace(reviewer="codex", reviewer_model="gpt-5", reviewer_effort="xhigh"))
        self.assertEqual((t["reviewer"], t["reviewer_model"], t["reviewer_effort"]), ("codex", "gpt-5", "xhigh"))
        set_opts(t, argparse.Namespace(set=["reviewer-effort=high", "reviewer_model=default"]))
        self.assertEqual(t["reviewer_effort"], "high")
        self.assertNotIn("reviewer_model", t)


class ReviewedNamesItsCommit(unittest.TestCase):
    """#797: `reviewed --commit <sha>` records a round on the commit it reviewed, fixes committed
    since; only a commit on the task's branch. A throwaway git repo; hc and gh are never run."""

    def setUp(self):
        import argparse
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        from cmdspace import commands
        self.commands, self.argparse = commands, argparse
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        main, self.wt = os.path.join(self.root, "repo"), os.path.join(self.root, "wt")
        self.git(self.root, "init", "-q", "-b", "main", main)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(main, "config", k, v)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "base")
        self.git(main, "commit", "-q", "--allow-empty", "-m", "elsewhere")
        self.other = self.git(main, "rev-parse", "HEAD")
        self.git(main, "worktree", "add", "-q", "-b", "task/1", self.wt, "HEAD~1")
        self.store = Store([{"id": 1, "title": "Reactions", "state": "running", "mode": "worktree", "worktree": self.wt,
                             "branch": "task/1", "base": "main", "start": self.git(self.wt, "rev-parse", "HEAD"), "agents": [],
                             "review_gate": True}])
        self.store.loc["folder"] = main
        self.task = self.store.data["tasks"][0]
        for name, value in (("open_store", lambda args, write=True, wait=None: self.store), ("view", lambda s, t, live=None, helpers=(): dict(t)),
                            ("say", lambda *a: None), ("review_limits", lambda *a: (True, 3))):
            p = mock.patch.object(commands, name, value)
            p.start()
            self.addCleanup(p.stop)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, words):
        self.git(self.wt, "commit", "-q", "--allow-empty", "-m", words)
        return self.git(self.wt, "rev-parse", "HEAD")

    def reviewed(self, commit=None):
        self.commands.cmd_reviewed(self.argparse.Namespace(id="SHEP-1", json=True, folder=None, report="one major, fixed",
                                                           commit=commit))
        return self.task["reviews"][-1]["head"]

    def test_a_round_on_the_commit_it_reviewed(self):
        a = self.commit("reactions on the left")
        b = self.commit("the round's fixes")
        self.assertEqual(self.reviewed(a[:9]), a)
        self.task["head"] = b
        refusal = self.commands.review_refusal(self.store, self.task, self.wt)
        self.assertIn(f"your final commit {b[:7]} (rounds are recorded on {a[:7]})", refusal)
        self.assertEqual(self.reviewed(), b)  # by default HEAD, as before
        self.assertIsNone(self.commands.review_refusal(self.store, self.task, self.wt))

    def test_uncommitted_fixes_still_record_the_named_commit(self):
        a = self.commit("reactions on the left")
        with open(os.path.join(self.wt, "fix.txt"), "w") as f:
            f.write("a fix")
        self.git(self.wt, "add", "fix.txt")
        with self.assertRaises(Exception):
            self.reviewed()
        self.assertEqual(self.reviewed(a), a)

    def test_only_a_commit_on_its_branch(self):
        self.commit("reactions on the left")
        for bad in (self.other, "nope"):
            with self.assertRaises(Exception):
                self.reviewed(bad)
        self.assertNotIn("reviews", self.task)

    def test_a_reported_round_keeps_its_verdict_and_risk_lines(self):
        """dmalis/shepherdr#739: a worker's --report kept its words on one line, so the sync's merge gate (and every
        reader of the verdict line) found no verdict in it. Its lines are kept now, spaces tidied, so they read as
        written; a round recorded before, flattened, reads as before (no verdict)."""
        import shepherdr_task.review_log as rl
        self.commit("reactions on the left")
        report = ("Round 1: one major,  fixed in 3b1c.\n\n   Nothing left at or above Must fix.  \n"
                  "Risky change: no\nVerdict: nothing to fix\n")
        self.commands.cmd_reviewed(self.argparse.Namespace(id="SHEP-1", json=True, folder=None, report=report,
                                                           commit=None))
        text = self.task["reviews"][-1]["text"]
        self.assertEqual(text, "Round 1: one major, fixed in 3b1c.\nNothing left at or above Must fix.\n"
                               "Risky change: no\nVerdict: nothing to fix")
        self.assertEqual((rl.verdict(text), rl.risk(text)), ("clear", {"risky": False}))
        old = " ".join(report.split())
        self.assertEqual((rl.verdict(old), rl.risk(old)), (None, None), "an old flattened round: no verdict, as before")
        long = "\n".join(f"finding {i}: " + "x" * 60 for i in range(60)) + "\nRisky change: yes - a migration\n" \
               "Verdict: must fix"
        kept = rl.report_kept(long)
        self.assertEqual(len(kept), rl.REPORT_MAX)
        self.assertTrue(kept.startswith("finding 0: "))
        self.assertEqual((rl.verdict(kept), rl.risk(kept)), ("must_fix", {"risky": True, "why": "a migration"}),
                         "a long report is cut in the middle, never its last two lines")
        self.assertEqual(rl.report_kept(None), "")


class ReviewedFindsTheTaskWorktree(unittest.TestCase):
    """#1443/#1444: a task added to work in the folder itself, the folder on an unrelated branch, its worker in a
    worktree of its own on a branch off main. reviewed checks and stamps that branch, never the folder's HEAD; edit
    --branch adopts the existing branch; add warns. A throwaway git repo; hc and gh are never run."""

    def setUp(self):
        import argparse
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        from cmdspace import commands
        import shepherdr_task.launch as launch
        self.commands, self.launch, self.argparse, self.mock = commands, launch, argparse, mock
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.main, self.wt = os.path.join(self.root, "repo"), os.path.join(self.root, "mine")
        self.git(self.root, "init", "-q", "-b", "main", self.main)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(self.main, "config", k, v)
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "base")
        self.git(self.main, "switch", "-q", "-c", "unrelated")
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "someone else's work")
        self.unrelated = self.git(self.main, "rev-parse", "HEAD")
        self.git(self.main, "worktree", "add", "-q", "-b", "fix", self.wt, "main")
        self.git(self.wt, "commit", "-q", "--allow-empty", "-m", "the fix")
        self.fix = self.git(self.wt, "rev-parse", "HEAD")
        self.store = Store([{"id": 1, "title": "Reactions", "state": "running", "mode": "here", "agents": [],
                             "review_gate": True, "started": 0, "folder_start": self.unrelated}])
        self.store.loc["folder"] = self.main
        self.task = self.store.data["tasks"][0]
        self.said = []
        for name, value in (("open_store", lambda args, write=True, wait=None: self.store), ("view", lambda s, t, live=None, helpers=(): {**t, "status": t["state"]}),
                            ("say", lambda a, v, text=None: self.said.append(text)), ("review_limits", lambda *a: (True, 3))):
            p = mock.patch.object(commands, name, value)
            p.start()
            self.addCleanup(p.stop)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.main)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def reviewed(self, commit=None, folder=None):
        self.commands.cmd_reviewed(self.argparse.Namespace(id="SHEP-1", json=True, folder=folder, report="clean",
                                                           commit=commit))
        return self.task["reviews"][-1]["head"]

    def test_commit_from_the_workers_worktree_is_accepted(self):
        self.assertEqual(self.reviewed(self.fix, folder=self.wt), self.fix)

    def test_commit_named_from_inside_the_worktree(self):
        os.chdir(self.wt)
        self.assertEqual(self.reviewed(self.fix[:9], folder=self.main), self.fix)

    def test_without_commit_stamps_the_worktree_head_not_the_folders(self):
        self.assertEqual(self.reviewed(folder=self.wt), self.fix)
        self.assertNotEqual(self.task["reviews"][-1]["head"], self.unrelated)
        self.assertIn(f"fix in {self.wt}", self.said[-1])

    def test_from_the_folder_a_commit_elsewhere_is_refused_with_the_way_out(self):
        with self.assertRaises(self.commands.Fail) as e:
            self.reviewed(self.fix)
        self.assertIn("edit SHEP-1 --branch", str(e.exception))
        self.assertNotIn("reviews", self.task)

    def test_ready_never_calls_an_untouched_folder_nothing_to_review_while_work_is_elsewhere(self):
        self.assertTrue(self.commands.unchanged_folder(self.store, self.task))
        os.chdir(self.wt)
        self.assertFalse(self.commands.unchanged_folder(self.store, self.task))

    def edit(self, **kw):
        args = dict(id="SHEP-1", json=True, folder=None, title=None, prompt=None, prompt_file=None, base=None, after=None,
                    at=None, in_=None, here=False, worktree=False, branch=None, pr=None, space=None, move_to=None)
        args.update(kw)
        with self.mock.patch.object(self.commands, "set_opts", lambda *a, **k: None), \
                self.mock.patch.object(self.commands, "set_notes", lambda *a, **k: None), \
                self.mock.patch.object(self.commands, "take_pr", lambda *a, **k: None), \
                self.mock.patch.object(self.launch, "branch_problem", lambda *a: None):
            self.commands.cmd_edit(self.argparse.Namespace(**args))

    def test_edit_branch_adopts_the_existing_branch_once_started(self):
        self.edit(worktree=True, branch="fix")
        t = self.task
        self.assertEqual((t["mode"], t["branch"], os.path.realpath(t["worktree"]), t["base"]),
                         ("worktree", "fix", os.path.realpath(self.wt), "main"))
        self.assertEqual(t["start"], self.git(self.main, "rev-parse", "main"))
        self.assertNotIn("folder_start", t)
        # from the folder, without --commit: the branch's newest commit, never the folder's HEAD
        self.assertEqual(self.reviewed(), self.fix)
        t["head"] = self.fix
        self.assertIsNone(self.commands.review_refusal(self.store, t, t["worktree"]))

    def test_edit_branch_checked_out_nowhere_gets_a_worktree(self):
        self.git(self.main, "branch", "lonely", "main")
        made = []
        def folder_for(s, t):
            made.append(t["branch"])
            t["worktree"] = self.wt
        with self.mock.patch.object(self.launch, "folder_for", folder_for):
            self.edit(branch="lonely")
        self.assertEqual((made, self.task["mode"]), (["lonely"], "worktree"))

    def test_edit_branch_refuses_a_missing_branch_or_another_tasks(self):
        with self.assertRaises(self.commands.Fail):
            self.edit(branch="no-such-branch")
        self.store.data["tasks"].append({"id": 2, "title": "Other", "state": "running", "branch": "fix", "agents": []})
        with self.assertRaises(self.commands.Fail) as e:
            self.edit(branch="fix")
        self.assertIn('"Other"', str(e.exception))
        self.assertEqual(self.task["mode"], "here")

    def test_edit_branch_refused_once_ready(self):
        self.task["state"] = "ready"
        with self.assertRaises(self.commands.Fail):
            self.edit(branch="fix")

    def test_add_warns_when_the_folder_is_on_another_branch(self):
        warn = self.commands.shared_branch_warning(self.store, self.task)
        self.assertIn("is on unrelated, not main", warn)
        self.assertIsNone(self.commands.shared_branch_warning(self.store, {**self.task, "mode": "worktree"}))
        self.git(self.main, "switch", "-q", "main")
        self.assertIsNone(self.commands.shared_branch_warning(self.store, self.task))


class HeldAnswerMarks(unittest.TestCase):
    """dmalis/shepherdr#535: an artifact page's answer held for its agent carries a mark, and the page asks after it:
    held while it waits, sent once it went (held_pass, or the first message of the agent that restarts its task), lost
    once it was dropped. A throwaway store; hc is never run."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.news as news
        import shepherdr_task.held_marks as marks
        self.news, self.marks = news, marks
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = {"state": "live", "status": {"app": "claude", "state": "blocked"}, "labels": {}}
        self.sent = []
        for obj, name, value in ((news, "HELD", os.path.join(self.tmp, "held.json")), (news, "STORE", self.tmp),
                                 (marks, "SENT", os.path.join(self.tmp, "sent.json")), (marks, "STORE", self.tmp),
                                 (marks, "GOING", os.path.join(self.tmp, "going.json")),
                                 (news, "hc_json", lambda *a: self.state), (news, "typing", lambda *a, **k: None),
                                 (news, "plain_send", lambda to, text: self.sent.append((to, text)) or True)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_held_then_sent_once_its_agent_takes_it(self):
        self.news.hold("t7", "Ship it", mark="ab12cd34ef56ab78")
        self.news.hold("t7", "a plain note")
        self.news.held_pass({})
        self.assertEqual(self.marks.state(["ab12cd34ef56ab78", "0000000000000000"]), {"ab12cd34ef56ab78": "held", "0000000000000000": "lost"})
        self.state["status"]["state"] = "idle"
        self.news.held_pass({})
        self.assertEqual(self.sent, [("t7", "Ship it\n\na plain note")])
        self.assertEqual(self.marks.state(["ab12cd34ef56ab78"]), {"ab12cd34ef56ab78": "sent"})

    def test_dropped_once_kept_too_long_or_its_agent_ended(self):
        from unittest import mock
        self.news.hold("t7", "Ship it", mark="ab12cd34ef56ab78")
        self.news.hold("t8", "Later", mark="cd34ef56ab78ab12")
        with mock.patch.object(self.news, "now", lambda: 10 ** 15):
            self.news.held_pass({})
        self.assertEqual(self.sent, [])
        self.assertEqual(self.marks.state(["ab12cd34ef56ab78", "cd34ef56ab78ab12"]), {"ab12cd34ef56ab78": "lost", "cd34ef56ab78ab12": "lost"})

    def start_again(self, fails=False):
        from unittest import mock
        from cmdspace import commands
        seen = []
        s = types.SimpleNamespace(dirty=False, key=lambda t: "SHOP-2")

        def start(s, t, space, key, argv, message, parent, nudge, by=None):
            # while its agent starts, the page still sees it held
            seen.append((message, self.marks.state(["ab12cd34ef56ab78"])["ab12cd34ef56ab78"]))
            if fails:
                raise commands.Fail("hc run failed")
            return {"address": "t9"}, True
        with mock.patch.object(commands, "live_agents", lambda key: []), mock.patch.object(commands, "_start_again", start):
            if fails:
                with self.assertRaises(commands.Fail):
                    commands.start_again(s, {"id": 7, "state": "running"}, "sp1")
            else:
                commands.start_again(s, {"id": 7, "state": "running"}, "sp1")
        return seen

    def test_a_stopped_tasks_next_agent_gets_it_in_its_first_message(self):
        self.news.hold("t7", "Ship it", task="SHOP-2", mark="ab12cd34ef56ab78")
        seen = self.start_again()
        self.assertIn("Ship it", seen[0][0])
        self.assertEqual(seen[0][1], "held")
        self.assertEqual(self.marks.state(["ab12cd34ef56ab78"]), {"ab12cd34ef56ab78": "sent"})

    def test_a_start_that_fails_keeps_it_held_with_its_mark(self):
        self.news.hold("t7", "Ship it", task="SHOP-2", mark="ab12cd34ef56ab78")
        self.assertEqual(self.start_again(fails=True)[0][1], "held")
        self.assertEqual(self.marks.state(["ab12cd34ef56ab78"]), {"ab12cd34ef56ab78": "held"})
        with open(self.news.HELD) as f:
            back = json.load(f)["t7"]
        self.assertEqual([(x["text"], x["mark"], x["task"]) for x in back], [("Ship it", "ab12cd34ef56ab78", "SHOP-2")])
        # and the next start that works takes it: sent
        self.start_again()
        self.assertEqual(self.marks.state(["ab12cd34ef56ab78"]), {"ab12cd34ef56ab78": "sent"})

    def test_the_cli_keeps_its_mark_and_says_where_it_is(self):
        store = os.path.join(self.tmp, "store")
        env = {**os.environ, "SHEPHERDR_TASK_STORE": store}
        tool = os.path.join(BIN, "shepherdr-task")
        r = subprocess.run([sys.executable, tool, "_hold", "t7", "--mark", "ab12cd34ef56ab78"], input="Ship it", env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(store, ".held.json")) as f:
            self.assertEqual(json.load(f)["t7"][0]["mark"], "ab12cd34ef56ab78")
        r = subprocess.run([sys.executable, tool, "_held-state", "ab12cd34ef56ab78", "cd34ef56ab78ab12"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"ab12cd34ef56ab78": "held", "cd34ef56ab78ab12": "lost"})


class ReviewerThatNeverAnswers(unittest.TestCase):
    """#1439, #1450: a reviewer that never started (nothing on its screen), froze on its first turn or ended in an
    error was waited on for many minutes, then counted as a round. Each tick now ends a stuck one and tells its worker
    once, with why and what to do next. A fake hc: nothing real runs."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.reviewers as reviewers
        import shepherdr_task.tick as tick
        import shepherdr_task.news as news
        self.rv = reviewers
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = [10_000_000]
        self.screens, self.records, self.killed, self.sent = {}, {}, [], []
        ls = lambda: {"terminals": [{"address": a, "state": "live"} for a in self.records]}  # noqa: E731

        def hc_json(*args):
            if args[0] == "ls":
                self.assertEqual(args[1:], ("--label", "shepherdr.role=reviewer"))
                return ls()
            return self.records.get(args[1])

        def kill(verb, k):
            self.killed.append(k["address"])
            self.records.pop(k["address"], None)
            return subprocess.CompletedProcess([], 0)
        for target, name, value in ((reviewers, "STATE", os.path.join(self.tmp, ".reviewers.json")), (reviewers, "STORE", self.tmp),
                                    (reviewers, "hc_json", hc_json), (reviewers, "now", lambda: self.clock[0]),
                                    (tick, "quiet_hc", kill), (news, "send_or_hold", lambda a, m: self.sent.append((a, m)) or "sent"),
                                    (reviewers.shutil, "which", lambda name: "/usr/bin/" + name)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def reviewer(self, address, agent="codex", **k):
        self.records[address] = dict({"address": address, "name": f"shop-{address}-review", "parent": "t1", "state": "live",
                                      "created_ms": self.clock[0], "turn": 0, "cwd": self.tmp, "agent": agent,
                                      "labels": {"shepherdr.role": "reviewer", "shepherdr.agent": agent, "shepherdr.task": "dev-shop#1"}}, **k)

    def tick(self, seconds=0):
        self.clock[0] += seconds * 1000
        report = {}
        self.rv.reviewer_pass(report, read=lambda a: self.screens.get(a, ""))
        return report.get("reviewers", [])

    def test_one_that_never_starts_is_ended_and_its_worker_told_once(self):
        self.reviewer("t5")
        self.assertEqual(self.tick(30), [])
        self.assertEqual(self.tick(30), [])
        got = self.tick(40)
        self.assertEqual(got, [{"reviewer": "shop-t5-review", "why": "blank", "task": "dev-shop#1", "ended": True}])
        self.assertEqual(self.killed, ["t5"])
        (to, msg), = self.sent
        self.assertEqual(to, "t1")
        self.assertIn("never started", msg)
        self.assertIn("no review round: don't record it with reviewed", msg)
        self.assertIn("I ended it.", msg)
        self.assertIn("review with the other CLI only if that notice offers it again, its command `env", msg)
        self.assertIn("claude --permission-mode dontAsk", msg)
        self.assertIn("question tool", msg)
        self.assertEqual(self.tick(60), [])
        self.assertEqual(len(self.sent), 1)

    def test_a_mac_hears_of_the_hidden_permission_prompt(self):
        from unittest import mock
        self.reviewer("t5")
        with mock.patch.object(self.rv.platform, "system", return_value="Darwin"):
            self.tick(100)
        self.assertIn("system permission prompt for codex", self.sent[0][1])
        self.sent.clear()
        self.reviewer("t6", agent="claude")
        with mock.patch.object(self.rv.platform, "system", return_value="Darwin"):
            self.tick(100)
        self.assertNotIn("permission prompt", self.sent[0][1])
        self.assertIn("codex --no-daemon", self.sent[0][1])

    def test_one_frozen_on_its_first_turn_is_ended_but_one_at_work_is_not(self):
        # dmalis/shepherdr#212: at work, as herdr-core reports it (one with no status hasn't begun its session)
        self.reviewer("t5", status={"app": "codex", "state": "working"})
        self.reviewer("t6", status={"app": "codex", "state": "working"})
        for i in range(12):
            # a timer ticking is no change; files read are
            self.screens["t5"] = f"› review it\n\n• Working ({i}m {i * 7}s • esc to interrupt)\n\n  100% context left"
            self.screens["t6"] = f"• Working ({i}m)\n• Ran git diff main -- file{'x' * i}.py"
            got = self.tick(30)
            if i < 10:
                self.assertEqual(got, [], i)
        self.assertEqual(self.killed, ["t5"])
        msg = self.sent[0][1]
        self.assertIn("froze before its first answer", msg)
        self.assertIn('its last line: "100% context left"', msg)

    def test_one_that_finished_a_turn_is_left_alone(self):
        self.reviewer("t5", turn=1)
        self.screens["t5"] = "Must fix: none"
        for _ in range(15):
            self.assertEqual(self.tick(30), [])

    def wake_setup(self):
        """A task at work with two reviewers Herdr started for its open round, and its worker t1."""
        from unittest import mock
        self.terms = {"t1": {"address": "t1", "state": "live", "status": {"state": "working"}},
                      "t5": {"address": "t5", "state": "live", "turn": 0, "status": {"state": "working"}},
                      "t7": {"address": "t7", "state": "live", "turn": 0, "status": {"state": "working"}}}
        self.task = {"id": 1, "state": "running", "started": 1,
                     "review_round": {"id": "rd-1", "state": "open", "slots": [{"state": "running"}, {"state": "running"}]},
                     "review_launches": [{"id": "rv-a", "address": "t5", "name": "shop-1-review", "state": "running",
                                          "round_id": "rd-1"},
                                         {"id": "rv-b", "address": "t7", "name": "shop-1-review-2", "state": "running",
                                          "round_id": "rd-1"}]}
        self.task["review_round"]["slots"][0]["launch"] = "rv-a"
        self.task["review_round"]["slots"][1]["launch"] = "rv-b"
        self.s = types.SimpleNamespace(ref=lambda t: "SHOP-1", key=lambda t: "dev-shop#1", dirty=False)
        self.woken = []
        self.answers = {"rv-a": "Verdict: nothing to fix", "rv-b": "Verdict: nothing to fix", "rv-c": "Verdict: must fix"}

        def send_or_hold(address, text, how="send", for_task=None, mark=None):
            self.woken.append((address, text, for_task))
            return "sent"
        for target, value in (("shepherdr_task.news.send_or_hold", send_or_hold),
                              ("shepherdr_task.news.screen_raw", lambda *a, **k: ""),   # its screen: asks nothing
                              ("shepherdr_task.review_records.answer_of",   # its own log: the answer, or none yet
                               lambda s, t, row, k: (self.answers.get(row["id"]), None, None))):
            p = mock.patch(target, value)
            p.start()
            self.addCleanup(p.stop)

    def wake(self):
        report = {}
        got = self.rv.task_wake(self.s, self.task, report, get=self.wake_get, worker="t1")
        return got, report

    def wake_get(self, verb, *a):
        if verb == "ls":   # hc ls --label k=v
            k, _, v = a[1].partition("=")
            return {"terminals": [x for x in self.terms.values() if (x.get("labels") or {}).get(k) == v]}
        return self.terms.get(a[0])

    def test_an_unconfirmed_start_never_takes_the_wake_before_it_settles(self):
        """dmalis/shepherdr#741 item 2: a slot left "starting" (its start never confirmed, no launch row) beside one
        that finished. Herdr-core shows it began and is still at it: no wake yet. Once it is past and the worker is
        told, reviewed reads it on (adopt): that reviewer's own end is a wait of its own, woken again."""
        from shepherdr_task.reviewers import STARTING_MS
        self.wake_setup()
        rnd = self.task["review_round"]
        rnd["slots"][1] = {"slot": 2, "agent": "codex", "state": "starting", "launch": "rv-x", "name": "shop-1-review-2",
                           "at": self.clock[0]}
        self.task["review_launches"] = self.task["review_launches"][:1]
        self.terms["t7"]["labels"] = {"shepherdr.review": "rv-x"}   # it began: herdr-core knows it by its label
        self.terms["t1"]["status"] = {"state": "idle"}
        self.terms["t5"].update(turn=1, status={"state": "idle"})
        self.clock[0] += STARTING_MS
        self.assertIsNone(self.wake()[0], "the one never confirmed is still at work: not settled")
        self.terms["t7"].update(turn=1, status={"state": "idle"})
        self.assertEqual(self.wake()[0], "t1")
        self.assertEqual(self.task["review_woke"], "rd-1:rv-a,rv-x?")
        # its worker's reviewed reads it on (adopt: a running row, the same launch id); it works again, then ends
        rnd["slots"][1]["state"] = "running"
        self.task["review_launches"].append({"id": "rv-x", "address": "t7", "name": "shop-1-review-2", "state": "running",
                                             "round_id": "rd-1"})
        self.task["review_launches"][0]["state"] = "recorded"
        self.terms["t7"].update(turn=2, status={"state": "working"})
        self.assertIsNone(self.wake()[0])
        self.terms["t7"].update(status={"state": "idle"})
        self.answers["rv-x"] = "Verdict: nothing to fix"
        self.assertEqual(self.wake()[0], "t1", "its own end: a wait of its own")
        self.assertEqual(len(self.woken), 2)

    def test_a_slot_never_started_never_holds_the_others_back(self):
        """dmalis/shepherdr#741 item 2: a crash before a slot's start left it "waiting" with no launch: once that start
        can no longer be in progress, the others' end wakes the worker (its reviewed starts or reads the rest)."""
        from shepherdr_task.reviewers import STARTING_MS
        self.wake_setup()
        rnd = self.task["review_round"]
        rnd["at"] = self.clock[0]
        rnd["slots"][1] = {"slot": 2, "agent": "codex", "state": "waiting", "at": self.clock[0]}
        self.task["review_launches"] = self.task["review_launches"][:1]
        self.terms["t1"]["status"] = {"state": "idle"}
        self.terms["t5"].update(turn=1, status={"state": "idle"})
        self.assertIsNone(self.wake()[0], "its reviewed may be starting it now")
        self.clock[0] += STARTING_MS
        self.assertEqual(self.wake()[0], "t1")
        self.assertEqual(self.task["review_woke"], "rd-1:rv-a")
        rnd["slots"][1]["launch"] = "rv-y"
        rnd["slots"][1]["state"] = "waiting"
        self.assertIsNone(self.wake()[0], "one with a launch is reviewed's own start: its words say what next")

    def test_a_failed_hc_get_is_unknown_and_keeps_the_wake(self):
        """The Assistant's check, Codex's case: a transient `hc get` failure on a reviewer is unknown, never settled:
        no wake and the once-key stays unused; it wakes once herdr-core answers that the reviewer has ended."""
        self.wake_setup()
        self.terms["t1"]["status"] = {"state": "idle"}
        self.terms["t5"].update(turn=1, status={"state": "idle"})
        self.terms["t7"].update(turn=1, status={"state": "idle"})
        down = {"get": True, "ls": True}

        def get(verb, *a):
            if verb == "get" and a[0] == "t7" and down["get"]:
                return None   # hc get failed
            if verb == "ls":
                if down["ls"]:
                    return None   # and the label lookup too
                return {"terminals": [x for x in self.terms.values() if x["address"] == "t7"]}
            return self.terms.get(a[0])
        wake = lambda: self.rv.task_wake(self.s, self.task, {}, get=get, worker="t1")
        self.assertIsNone(wake(), "unknown: never settled")
        self.assertNotIn("review_woke", self.task, "the once-key stays unused")
        down["ls"] = False
        self.terms["t7"]["state"] = "finished"
        self.assertEqual(wake(), "t1", "herdr-core answers: it ended")
        self.assertEqual(len(self.woken), 1)

    def test_a_crash_mid_start_with_no_launch_rows_wakes_its_worker(self):
        """The Assistant's check: a round whose only reviewer start is left "starting" with no launch row (reviewed
        died mid-start) is visited too; once that start can no longer be in progress its idle worker is told once to
        run reviewed, which reads it (or makes it the person's)."""
        from shepherdr_task.reviewers import STARTING_MS
        self.wake_setup()
        rnd = self.task["review_round"]
        rnd["slots"] = [{"slot": 1, "agent": "codex", "state": "starting", "launch": "rv-x", "name": "shop-1-review",
                         "at": self.clock[0]}]
        self.task["review_launches"] = []
        self.terms["t1"]["status"] = {"state": "idle"}
        self.assertIsNone(self.wake()[0], "its reviewed may still be at that start")
        self.clock[0] += STARTING_MS
        self.assertEqual(self.wake()[0], "t1")
        self.assertIn("shop-1-review", self.woken[0][1])
        self.assertIsNone(self.wake()[0], "once")

    def test_the_tick_visits_a_round_with_no_launch_rows(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "mods", "tasks", "bin", "shepherdr_task", "tick.py")) as f:
            self.assertIn('(t.get("review_launches") or t.get("review_round"))', f.read())

    def test_a_finished_reviewer_wakes_its_idle_worker_once(self):
        """dmalis/shepherdr#725: every reviewer Herdr started for a task's round gave its answer (or ended) while its
        worker sat idle (a message had cut its wait short): the worker hears once to run reviewed, by the news path,
        never keys in either agent. A worker at work hears nothing (its own wait sees the end)."""
        from shepherdr_task.ask_closed import MARKED
        self.wake_setup()
        self.terms["t1"]["status"] = {"state": "idle"}
        self.assertEqual(self.wake()[0], None, "both at work: nothing to collect")
        self.terms["t5"].update(turn=1, status={"state": "idle"})
        self.assertEqual(self.wake()[0], None, "one still at work: never woken for half a round")
        self.terms["t7"].update(state="finished")   # ended (its answer kept, or none): reviewed says which
        self.terms["t1"]["status"] = {"state": "working"}
        self.assertEqual(self.wake()[0], None, "a worker at work is never nudged")
        self.terms["t1"]["status"] = {"state": "idle"}
        got, report = self.wake()
        self.assertEqual(got, "t1")
        (to, msg, for_task), = self.woken
        self.assertEqual((to, for_task), ("t1", "dev-shop#1"), "a notice about its task: held while the person stops it")
        self.assertIn("your reviewers shop-1-review and shop-1-review-2 are done", msg)
        self.assertIn("reviewed SHOP-1`", msg)
        self.assertIn("It is no review round until you do", msg)
        self.assertTrue(MARKED.match(msg), "Herdr's own notice, marked: never read as someone writing to an open ask")
        self.assertEqual(report["reviewers"], [{"reviewer": "shop-1-review, shop-1-review-2", "why": "finished",
                                                "task": "dev-shop#1", "ended": False}])
        self.assertEqual(self.task["review_woke"], "rd-1:rv-a,rv-b")
        self.assertTrue(self.s.dirty)
        self.assertEqual(self.wake()[0], None, "once for that set of reviewers")
        # review round 3: its worker collected one (that row no longer running): the same wait, no second notice
        self.task["review_launches"][0]["state"] = "recorded"
        self.assertEqual(self.wake()[0], None)
        self.assertEqual(len(self.woken), 1)
        # one started again for the same round: a new wait, so a new notice once it is done
        self.task["review_launches"][1].update(state="failed")
        self.task["review_launches"].append({"id": "rv-c", "address": "t8", "name": "shop-1-review-2", "state": "running",
                                             "round_id": "rd-1"})
        self.task["review_round"]["slots"][1]["launch"] = "rv-c"
        self.terms["t8"] = {"address": "t8", "state": "live", "turn": 1, "status": {"state": "error"}}
        self.assertEqual(self.wake()[0], "t1", "an error is settled too: reviewed records it as the person's")
        self.assertEqual(self.task["review_woke"], "rd-1:rv-a,rv-c")
        self.assertEqual(len(self.woken), 2)

    def test_an_idle_reviewer_with_no_answer_wakes_only_once_reviewed_can_act(self):
        """Review round 3: Codex's answer is in, Claude Code sits at rest with none in its log: reviewed would only say
        "still reviewing" for collect's moment (LOST_MS), so its worker hears once that has passed, never before."""
        from shepherdr_task.review_records import LOST_MS
        self.wake_setup()
        self.answers["rv-b"] = None
        self.terms["t1"]["status"] = {"state": "idle"}
        self.terms["t5"].update(turn=1, status={"state": "idle"})
        self.terms["t7"].update(turn=1, status={"state": "idle"})
        self.assertEqual(self.wake()[0], None, "no answer yet: maybe still writing it")
        self.clock[0] += LOST_MS // 2
        self.assertEqual(self.wake()[0], None)
        self.clock[0] += LOST_MS
        self.assertEqual(self.wake()[0], "t1", "past collect's moment: reviewed starts it again")
        self.assertEqual(len(self.woken), 1)
        # the final check's finding: one moment, collect's own, so the worker's reviewed right after the wake acts
        row = self.task["review_launches"][1]
        self.assertNotIn("wake_quiet", row)
        self.assertGreaterEqual(self.clock[0] - row["quiet_since"], LOST_MS)
        from shepherdr_task import review_records
        k = dict(self.terms[row["address"]], state="live")
        with unittest.mock.patch("shepherdr_task.review_records.now", lambda: self.clock[0]), \
                unittest.mock.patch("shepherdr_task.review_records.end", lambda row, k: "ended"), \
                unittest.mock.patch("shepherdr_task.review_records.hc_json", lambda *a: k):
            rec, why, _ = review_records.collect(self.s, self.task, row, None)
        self.assertIsNone(rec)
        self.assertNotEqual(why, "waiting", "never \"still reviewing\" right after the wake")
        self.assertEqual(row["state"], "failed")

    def test_no_wake_while_stopped_starting_or_with_its_worker_gone(self):
        self.wake_setup()
        for k in ("t1", "t5", "t7"):
            self.terms[k].update(turn=1, status={"state": "idle"})
        self.task["stopped_by"] = "you"
        self.assertEqual(self.wake()[0], None, "the person's Stop: its worker stays as they left it")
        self.task.pop("stopped_by")
        self.task["review_round"]["slots"][1]["state"] = "waiting"
        self.assertEqual(self.wake()[0], None, "reviewed is starting one: its own words say what next")
        self.task["review_round"]["slots"][1]["state"] = "running"
        self.terms["t1"]["state"] = "finished"
        self.assertEqual(self.wake()[0], None, "its worker gone: its next agent runs reviewed")
        self.terms["t1"]["state"] = "live"
        self.task["state"] = "done"
        self.assertEqual(self.wake()[0], None)
        self.task["state"] = "running"
        self.task["review_launches"] = []
        self.assertEqual(self.wake()[0], None, "nothing Herdr started: nothing to wake for")
        self.assertEqual(self.woken, [])

    def test_one_reviewer_without_a_round_wakes_too(self):
        """One reviewer (no review_round), as before #730's slots: its worker woken once when it finished."""
        self.wake_setup()
        self.task.pop("review_round")
        self.task["review_launches"] = self.task["review_launches"][:1]
        self.task["review_launches"][0].pop("round_id")
        self.terms["t1"]["status"] = {"state": "idle"}
        self.terms["t5"].update(turn=1, status={"state": "idle"})
        self.assertEqual(self.wake()[0], "t1")
        self.assertIn("your reviewer shop-1-review is done", self.woken[0][1])
        self.assertEqual(self.task["review_woke"], "rv-a")
        with open(os.path.join(BIN, "shepherdr_task", "tick.py")) as f:
            self.assertIn("task_wake(s, t, report)", f.read(), "each tick asks, for every task at work with a launch")

    def test_a_notice_for_a_stopped_task_is_held_back(self):
        """news' Stop guard (asks.held_back) holds a notice that names its task while the person has it stopped."""
        from unittest import mock
        from shepherdr_task import asks
        tasks = {"tasks": [{"id": 1, "stopped_by": "you"}]}
        path = os.path.join(self.tmp, "dev-shop.json")
        with mock.patch("shepherdr_task.store.store_files", lambda: [path]), \
                mock.patch("shepherdr_task.store.read_list", lambda p: tasks):
            self.assertTrue(asks.held_back({"text": "@notice Herdr: your reviewer is done", "for_task": "dev-shop#1"}))
            self.assertFalse(asks.held_back({"text": "@notice Herdr: something", "for_task": None}), "no task: as before")
            tasks["tasks"][0].pop("stopped_by")
            self.assertFalse(asks.held_back({"text": "@notice Herdr: your reviewer is done", "for_task": "dev-shop#1"}))

    def test_an_error_is_no_round_and_stays_to_be_read(self):
        """#1450: a reply cut off by the provider's filter ends the turn in an error, before any findings."""
        self.reviewer("t5", turn=1, status={"app": "codex", "state": "error", "msg": "This content can't be shown"})
        self.screens["t5"] = "This content can't be shown"
        got = self.tick(5)
        self.assertEqual(got[0]["why"], "error")
        self.assertFalse(got[0]["ended"])
        self.assertEqual(self.killed, [])
        msg = self.sent[0][1]
        self.assertIn('ended in an error before its findings ("This content can\'t be shown")', msg)
        self.assertIn("`hc read shop-t5-review`", msg)
        self.assertIn("don't record it with reviewed", msg)
        self.assertEqual(self.tick(30), [])

    def errored(self, words, screen="", **k):
        """dmalis/shepherdr#434: what its worker hears of a reviewer that ended in an error with these words."""
        self.sent.clear()
        self.reviewer("t5", turn=1, status={"app": "codex", "state": "error", "msg": words}, **k)
        self.screens["t5"] = screen or words
        self.tick(5)
        self.records.pop("t5")
        self.tick(5)
        (to, msg), = self.sent
        return msg

    def assertHandedToThePerson(self, msg):
        self.assertIn("don't start it again and don't review with the other CLI", msg)
        self.assertIn("Ask the person with your question tool", msg)
        self.assertIn("start the same reviewer again only once they say so", msg)
        self.assertNotIn("Start it once more", msg)
        self.assertNotIn("instead, its command", msg)
        self.assertNotIn("claude --permission-mode", msg)

    def test_a_quota_refusal_is_never_retried_on_the_other_cli(self):
        """dmalis/shepherdr#434, AGENTS.md: no retrying on another agent after a quota refusal."""
        for words, why in (("You've hit your usage limit. Upgrade to Pro or try again at 3:05 PM.", "Out of allowance until 3:05 PM"),
                           ("Claude AI usage limit reached|1764000000", "Out of allowance"),
                           ("exceeded retry limit, last status: 429 Too Many Requests", "Rate limited")):
            msg = self.errored(words)
            self.assertHandedToThePerson(msg)
            self.assertIn(f"Its provider refused it ({why})", msg)

    def test_a_sign_in_refusal_is_never_retried_on_the_other_cli(self):
        for words in ("Invalid API key · Please run /login", "unexpected status 401 Unauthorized: token expired"):
            msg = self.errored(words)
            self.assertHandedToThePerson(msg)
            self.assertIn("Its provider refused it (Signed out)", msg)

    def test_an_unknown_error_counts_as_a_refusal(self):
        for words in ("This content can't be shown", ""):
            msg = self.errored(words)
            self.assertHandedToThePerson(msg)
            self.assertIn("Herdr can't tell whether its provider refused it", msg)
        # bland words over a screen that states the limit: the screen says
        msg = self.errored("Something went wrong", screen="■ You've hit your usage limit. Try again at 4 PM.")
        self.assertHandedToThePerson(msg)
        self.assertIn("Its provider refused it (Out of allowance until 4 PM)", msg)

    def test_a_crash_or_an_outage_may_go_to_the_other_cli(self):
        for words in ("thread 'main' panicked at codex-rs/core/src/client.rs:412:9", "TypeError: Cannot read properties of undefined",
                      "stream disconnected before completion", "API Error: 529 Overloaded", "context window exceeded"):
            msg = self.errored(words)
            self.assertIn("Start it once more with a smaller prompt", msg, words)
            self.assertIn("review with the other CLI only if that notice offers it again, its command `env", msg, words)
            self.assertNotIn("refused", msg, words)
        # a crash's words that also name the provider's refusal: the refusal wins
        self.assertHandedToThePerson(self.errored("Traceback (most recent call last): ... usage limit exceeded"))

    def test_refusal_words_win_and_a_bare_exit_is_unsure(self):
        """Round 1's repros: an auth refusal inside a connection error, a 429 that names context, a bare exit."""
        for words, why in (("Connection failed: Authentication required", "Its provider refused it (Signed out)"),
                           ("429 Too Many Requests: Rate limit exceeded for this model. Reduce context length and try again.",
                            "Its provider refused it (Rate limited)"),
                           ("process exited with code 1", "Herdr can't tell whether its provider refused it")):
            msg = self.errored(words)
            self.assertHandedToThePerson(msg)
            self.assertIn(why, msg)

    def test_its_own_prompt_on_its_screen_is_no_refusal(self):
        prompt = "Review the fix for switching CLI after a quota refusal.\nCheck the usage limit words."
        crash = "thread 'main' panicked at codex-rs/core/src/client.rs:412:9"
        msg = self.errored(crash, screen=f"› Review the fix for switching CLI after a quota refusal.\n  Check the usage limit words.\n\n{crash}",
                           argv=["codex", "--no-daemon", prompt])
        self.assertIn("review with the other CLI only if that notice offers it again", msg)
        self.assertNotIn("refused", msg)

    def test_one_that_hasnt_begun_on_an_expired_sign_in_is_handed_to_the_person(self):
        """No status, turn 0, Codex's expired-token words (as service/sign-in.test.ts): never "start it once more"."""
        self.reviewer("t5")
        self.screens["t5"] = "■ Your access token could not be refreshed because your refresh token was already used. Please log out and sign in again."
        for _ in range(4):
            self.tick(30)
        self.assertEqual(self.killed, [])
        (to, msg), = self.sent
        self.assertTrue(msg.startswith("Herdr: your reviewer shop-t5-review hasn't begun its session:"), msg)
        self.assertHandedToThePerson(msg)
        self.assertIn("Its provider refused it (Signed out)", msg)
        for _ in range(8):
            self.tick(30)
        self.assertEqual(self.killed, ["t5"])
        self.assertHandedToThePerson(self.sent[-1][1])

    def test_pins_the_provider_words_refusals_rely_on(self):
        """dmalis/shepherdr#434: if one fails, upstream changed provider.provider_error: adapt shepherdr_task/refusals.py."""
        from shepherdr_task import provider, refusals
        self.assertEqual(provider.provider_error("nothing known here")["reason"], refusals.UNSURE)
        with open(os.path.join(BIN, "shepherdr_task", "provider.py")) as f:
            src = f.read()
        for reason in refusals.NOT_REFUSALS + refusals.STATED[1:]:
            self.assertIn(f'"{reason}', src, reason)
        self.assertIn("Rate limited", [r for _, r in provider.WORDS_PASSING])
        self.assertIn("message(k, why, words, ended, text)", open(os.path.join(BIN, "shepherdr_task", "reviewers.py")).read())

    def test_one_frozen_on_a_stated_limit_is_handed_to_the_person(self):
        self.reviewer("t5", status={"app": "codex", "state": "working"})
        self.screens["t5"] = "› review it\n\n■ You've hit your usage limit. Upgrade to Plus, or try again at 5:00 PM.\n\n  100% context left"
        for _ in range(12):
            self.tick(30)
        self.assertEqual(self.killed, ["t5"])
        msg = self.sent[0][1]
        self.assertIn("froze before its first answer", msg)
        self.assertHandedToThePerson(msg)

    def test_nothing_to_watch_costs_one_ls(self):
        self.assertEqual(self.tick(30), [])
        self.assertFalse(os.path.exists(self.rv.STATE))

    def test_the_brief_says_a_failed_reviewer_is_no_round(self):
        from shepherdr_task import templates
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            installed = f.read()
        for words in (templates.WORKER_MD, installed):
            self.assertIn(templates.our_name(templates.NOROUND_RULE), words)
        self.assertIn(templates.WORKER_MD_BEFORE_NOROUND, templates.OLD_WORKERS)


class ReviewerAtItsStartScreen(unittest.TestCase):
    """dmalis/shepherdr#212: a Codex reviewer on its folder-trust screen was "frozen before its first answer" after 5
    minutes and ended, twice; the worker switched to Claude Code, whose --add-dir trust screen it then answered itself.
    Now a reviewer at its start screen is left running for the person and its worker hears once, at once, what it
    waits on; the Claude reviewer reads its templates through a read rule, with no --add-dir and no trust screen; and a
    task's terminal can't press keys in its reviewer. A fake hc: nothing real runs."""
    setUp, reviewer, tick = ReviewerThatNeverAnswers.setUp, ReviewerThatNeverAnswers.reviewer, ReviewerThatNeverAnswers.tick

    def test_codex_on_its_trust_screen_is_left_running_and_its_worker_told_at_once(self):
        self.reviewer("t5")
        self.screens["t5"] = CODEX_TRUST_SCREEN
        got = self.tick(5)
        self.assertEqual(got, [{"reviewer": "shop-t5-review", "why": "startup", "task": "dev-shop#1", "ended": False}])
        (to, msg), = self.sent
        self.assertEqual(to, "t1")
        for words in ('Codex is waiting on its start screen ("Asks to trust this folder")', "hasn't read your prompt",
                      "the person's to answer", "card for it under Needs you", "Never press keys in it yourself",
                      "don't start another reviewer", "I left it running", " wait-for shop-t5-review --timeout 540`"):
            self.assertIn(words, msg)
        self.assertNotIn("froze", msg)
        # it waits on the person for as long as it takes: never ended, never told again
        for _ in range(30):
            self.assertEqual(self.tick(30), [])
        self.assertEqual(self.killed, [])
        self.assertEqual(len(self.sent), 1)

    def test_claude_on_its_add_dir_trust_screen_too(self):
        self.reviewer("t6", agent="claude")
        self.screens["t6"] = CLAUDE_ADD_DIR_SCREEN
        self.assertEqual(self.tick(5)[0]["why"], "startup")
        self.assertIn("Claude Code is waiting on its start screen", self.sent[0][1])
        self.assertEqual(self.killed, [])

    def test_once_answered_it_is_watched_again_and_a_real_freeze_still_ends_it(self):
        self.reviewer("t5")
        self.screens["t5"] = CODEX_TRUST_SCREEN
        self.tick(5)
        self.tick(240)
        # the person trusted the folder: its session begins, then hangs on "Working" with only its timer moving
        self.records["t5"]["status"] = {"app": "codex", "state": "working"}
        for i in range(11):
            self.screens["t5"] = f"› review it\n\n• Working ({i}m {i * 7}s • esc to interrupt)\n\n  100% context left"
            self.tick(30)
        self.assertEqual(self.killed, ["t5"])
        self.assertIn("froze before its first answer", self.sent[-1][1])
        # dmalis/shepherdr#346: the start-screen notice it had read is out of date once it began: it heard so
        self.assertEqual(len(self.sent), 3)
        self.assertIn("Herdr: your reviewer shop-t5-review has begun now", self.sent[1][1])
        self.assertIn("nobody needs to answer anything", self.sent[1][1])

    def test_a_notice_already_read_is_followed_by_one_that_it_began(self):
        """dmalis/shepherdr#346: the worker read "hasn't begun" while the person answered the screen; by its next look
        the reviewer was working. Now it hears once that the reviewer has begun, and nothing more while it works."""
        self.reviewer("t5")
        self.screens["t5"] = CODEX_TRUST_SCREEN
        self.tick(5)
        self.assertEqual(len(self.sent), 1)
        self.records["t5"]["status"] = {"app": "codex", "state": "working"}
        self.screens["t5"] = "› review it\n\n• Working (0s • esc to interrupt)"
        self.tick(5)
        (to, msg), = self.sent[1:]
        self.assertEqual(to, "t1")
        self.assertTrue(msg.startswith("Herdr: your reviewer shop-t5-review has begun now"), msg)
        for i in range(1, 4):
            self.screens["t5"] = f"› review it\n\n• Read src/x.py\n• Working ({i}s • esc to interrupt)"
            self.tick(5)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.killed, [])

    def test_a_blank_screen_is_no_word_that_it_began(self):
        """The review's case: an unreadable or blank screen while it still waits on the person hears nothing."""
        self.reviewer("t5")
        self.screens["t5"] = CODEX_TRUST_SCREEN
        self.tick(5)
        self.screens["t5"] = ""
        self.tick(5)
        self.assertEqual(len(self.sent), 1)
        self.screens["t5"] = CODEX_TRUST_SCREEN
        self.tick(5)
        self.assertEqual(len(self.sent), 2)   # told again, as before: it waits on its start screen once more
        self.assertNotIn("has begun", " ".join(m for _, m in self.sent))

    def test_a_reviewer_its_shell_holds_before_it_starts_is_told_with_the_prompt(self):
        """dmalis/shepherdr#560 (upstream 1663): a reviewer held by the person's shell (oh-my-zsh's update prompt) before
        its CLI ran: its worker hears within START_MS, with the prompt's words, that it is the person's to answer."""
        self.reviewer("t5")
        self.screens["t5"] = "[oh-my-zsh] Would you like to update? [Y/n] "
        self.assertEqual(self.tick(30), [])
        self.assertEqual(self.tick(50), [])
        got = self.tick(50)
        self.assertEqual(got, [{"reviewer": "shop-t5-review", "why": "screen", "task": "dev-shop#1", "ended": False}])
        msg = self.sent[0][1]
        self.assertIn('its last line: "[oh-my-zsh] Would you like to update? [Y/n]"', msg)
        self.assertIn("Your reviewer is waiting on a startup screen; answer it in its terminal", msg)
        self.assertIn("Never press keys in it yourself", msg)
        # the review's case: past five minutes it is still the person's (never ended as frozen)
        for _ in range(12):
            self.assertEqual(self.tick(30), [])
        self.assertEqual(self.killed, [])

    def test_an_unknown_screen_before_its_session_is_the_persons_too(self):
        self.reviewer("t5", agent="claude")
        self.screens["t5"] = "Allow external CLAUDE.md file imports?\n\n❯ 1. Yes, allow\n  2. No\n\nEnter to confirm · Esc to exit"
        self.assertEqual(self.tick(30), [])
        self.assertEqual(self.tick(50), [])
        got = self.tick(50)
        self.assertEqual(got, [{"reviewer": "shop-t5-review", "why": "screen", "task": "dev-shop#1", "ended": False}])
        msg = self.sent[0][1]
        self.assertIn("hasn't begun its session: Claude Code's screen has stayed the same for 90 s", msg)
        self.assertIn('its last line: "Enter to confirm · Esc to exit"', msg)
        self.assertIn("Your reviewer is waiting on a startup screen; answer it in its terminal", msg)
        # dmalis/shepherdr#560 (its review): a screen that asks something is the person's for as long as it takes, shown
        # on its task's card; never ended as frozen, never told again
        self.assertIn("Its screen asks something, so I left it running for the person: its task shows under Needs you", msg)
        self.assertNotIn("I'll end it as frozen", msg)
        for _ in range(30):
            self.assertEqual(self.tick(30), [])
        self.assertEqual((self.killed, len(self.sent)), ([], 1))

    def test_an_unknown_screen_that_asks_nothing_is_still_bounded(self):
        """A screen nobody knows that asks nothing: told early, still ended at 5 minutes unchanged, as before."""
        self.reviewer("t5", agent="claude")
        self.screens["t5"] = "Claude Code v9\n\n  loading plugins\n"
        self.tick(30), self.tick(50)
        self.assertEqual(self.tick(50)[0]["why"], "screen")
        self.assertIn("if its screen still hasn't changed 5 minutes in, I'll end it as frozen", self.sent[0][1])
        for _ in range(6):
            self.assertEqual(self.tick(30), [])
        self.assertEqual(self.killed, [])
        self.assertEqual(self.tick(30)[0]["why"], "frozen")
        self.assertEqual(self.killed, ["t5"])

    def test_a_statusless_freeze_on_working_still_ends_at_five_minutes(self):
        """The review's repro: #1439's fixture with no status from herdr-core (a Codex "Working" that never moves)."""
        self.reviewer("t5")
        for i in range(11):
            self.screens["t5"] = f"› review it\n\n• Working ({i}m {i * 7}s • esc to interrupt)\n\n  100% context left"
            self.tick(30)
        self.assertEqual(self.killed, ["t5"])
        self.assertEqual([m[:40] for _, m in self.sent], ["Herdr: your reviewer shop-t5-review hasn",
                                                          "Herdr: your reviewer shop-t5-review froz"])

    def test_a_held_notice_is_withdrawn_once_the_reviewer_moves_on(self):
        """A Codex worker busy in `hc wait` gets held messages only once idle: by then the screen may be gone."""
        from unittest import mock
        from shepherdr_task import news
        held = os.path.join(self.tmp, ".held.json")
        with mock.patch.object(news, "HELD", held), mock.patch.object(news, "STORE", self.tmp), \
                mock.patch.object(news, "send_or_hold", lambda a, m: news.hold(a, m) or "held"):
            news.hold("t1", "the person's own note")
            for address in ("t5", "t6"):
                self.reviewer(address)
                self.screens[address] = CODEX_TRUST_SCREEN
            self.tick(5)
            with open(held) as f:
                self.assertEqual(len(json.load(f)["t1"]), 3)
            # the person trusted t5's folder and its session began; t6 they ended (No)
            self.records["t5"]["status"] = {"app": "codex", "state": "working"}
            self.screens["t5"] = "› review it\n\n• Working (0s • esc to interrupt)"
            self.records.pop("t6")
            self.tick(5)
            with open(held) as f:
                self.assertEqual([x["text"] for x in json.load(f)["t1"]], ["the person's own note"])

    def test_the_claude_reviewer_reads_its_templates_by_a_rule_not_add_dir(self):
        import shlex
        from shepherdr_task import launch, settings
        cmd = settings.reviewer_command("claude", "opus", "high")
        self.assertNotIn("--add-dir", cmd)
        rule = "--allowedTools=Read(/" + settings.TEMPLATES.rstrip("/") + "/**)"
        self.assertIn(shlex.quote(rule), cmd)
        self.assertTrue(rule.startswith("--allowedTools=Read(//"))  # Claude Code's absolute path form
        # the worker's hc run of it is its own reviewer; a rule for any other folder or tool isn't
        own = lambda line: launch.helper_hc(shlex.split(line))  # noqa: E731
        base = "hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config"
        self.assertTrue(own(f"{base} {shlex.quote(rule)} --model opus 'review'"))
        self.assertTrue(own(f"{base} --add-dir={settings.TEMPLATES} 'review'"))  # a brief from before
        for bad in ("--allowedTools=Read(//etc/**)", "'--allowedTools=Bash(*)'", "--allowedTools=Edit",
                    shlex.quote(rule) + " --allowedTools=Edit", "--allowedTools " + shlex.quote(rule.partition("=")[2])):
            self.assertFalse(own(f"{base} {bad} 'review'"), bad)

    def test_pins_what_it_relies_on(self):
        """If one fails, upstream changed it: adapt shepherdr_task/reviewer_start.py."""
        from shepherdr_task import agents
        self.assertEqual(agents.startup_reason("codex", CODEX_TRUST_SCREEN), agents.REASONS["trust"])
        self.assertEqual(agents.startup_reason("claude", CLAUDE_ADD_DIR_SCREEN), agents.REASONS["trust"])
        with open(os.path.join(BIN, "shepherdr_task", "reviewers.py")) as f:
            src = f.read()
        self.assertIn("asked = reviewer_start.start_screen(k, text)", src)
        self.assertIn("if why in reviewer_start.WAITS:", src)


class ReviewerPacketCarriesTheProof(unittest.TestCase):
    """dmalis/shepherdr#678: the reviewer's packet (its prompt, kept as review-<id>.md in the task's temp folder) names
    every file of the task's proof page by its path on this machine, and its web link when there is one: the reviewer's
    sandbox reads files, so it can open each picture. On test_review_records' throwaway repo, task and fake hc (its
    ReviewedStartsAndRecords setUp, reused), with a proof page in a throwaway artifacts store."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import test_review_records as records
        from shepherdr_task import base, proof
        from shepherdr_task.store import folder_store_path
        rr = records.ReviewedStartsAndRecords
        for name in ("git", "commit", "reviewed"):
            setattr(self, name, types.MethodType(getattr(rr, name), self))
        rr.setUp(self)
        self.arts, service = os.path.join(self.root, "artifacts"), os.path.join(self.root, "service")
        os.makedirs(service)
        where = base.WHERE.path
        for obj, name, value in ((proof, "ARTIFACTS", self.arts),
                                 (base.WHERE, "path", lambda kind: service if kind == "service" else where(kind))):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.main = self.store.loc["folder"]
        self.list = folder_store_path(self.main, self.arts)[1]
        os.makedirs(os.path.dirname(self.list), exist_ok=True)
        self.page = self.made("fix-the-login-ab12", "Fix the login · Proof", 2,
                              ["index.html", "before.png", "shots/after-390-dark.png"])

    def made(self, aid, title, version, files, proof=True):
        """A page as shepherdr-artifact publish keeps it: its record, and its newest version's files on disk."""
        for f in files:
            path = os.path.join(self.arts, "files", aid, f"v{version}", f)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write("x")
        return {"id": aid, "title": title, "version": version, "folder": self.main, "task": "SHEP-1",
                "at": int(time.time() * 1000), "proof": proof, "files": files,
                "versions": [{"v": v} for v in range(1, version + 1)]}

    def publish(self, *pages):
        with open(self.list, "w") as f:
            json.dump({"folder": self.main, "artifacts": list(pages)}, f)

    def packet(self):
        if self.task.get("head") != self.git(self.wt, "rev-parse", "HEAD"):
            self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        self.assertEqual(os.path.basename(row["prompt"]), f"review-{row['id']}.md")
        with open(row["prompt"]) as f:
            return f.read()

    def named(self, page, packet):
        """Each of the page's files, by its path on this machine, one line each."""
        for f in page["files"]:
            path = os.path.join(self.arts, "files", page["id"], f"v{page['version']}", f)
            self.assertTrue(os.path.isfile(path))
            self.assertIn(f"\n- {path}\n", packet + "\n", f"the packet names {f} where its reviewer can read it")

    def test_the_packet_names_every_proof_file_by_its_path(self):
        self.publish(self.page)
        with open(os.path.join(self.root, "service", "web.json"), "w") as f:
            json.dump({"link": "https://box.example.ts.net/shepherdr/"}, f)
        packet = self.packet()
        self.named(self.page, packet)
        self.assertIn("Fix the login · Proof", packet)
        self.assertIn("https://box.example.ts.net/shepherdr/?artifact=fix-the-login-ab12", packet)

    def test_a_big_proof_page_names_every_file_too(self):
        page = self.made("big-proof-ef56", "Fix the login · Proof", 1,
                         ["index.html"] + [f"shots/step-{n:03}.png" for n in range(120)])
        self.publish(page)
        self.named(page, self.packet())

    def test_a_linked_machine_gives_its_hosts_link(self):
        from unittest import mock
        from shepherdr_task import review_proof
        self.publish(self.page)
        with mock.patch.object(review_proof, "core_link", lambda: "https://host.example.ts.net/shepherdr"):
            packet = self.packet()
        self.assertIn("https://host.example.ts.net/shepherdr/?artifact=fix-the-login-ab12", packet)

    def test_the_proof_a_refused_ready_named_is_the_one_reviewed(self):
        """ready --proof before its round: refused (a round is owed), and its proof is still the one the packet names,
        not the newest page it published as a proof."""
        import argparse
        from unittest import mock
        from cmdspace import commands
        older = self.made("older-proof-cd34", "An older page", 1, ["index.html", "older.png"], proof=False)
        self.publish(self.page, older)
        self.commit("fixed")
        args = argparse.Namespace(id="SHEP-1", json=True, folder=None, summary="Done.", details=None,
                                  proof="older-proof-cd34", agents_md=None, pr=None, nothing=False, told=None)
        with mock.patch.object(commands, "own_core_check", lambda: None), \
                mock.patch.object(commands, "collision", lambda *a, **k: None), \
                mock.patch.object(commands, "github", lambda s: None), \
                mock.patch.object(commands, "live_agents", lambda *a: []):
            with self.assertRaises(commands.Fail) as refused:
                commands.cmd_ready(args)
        self.assertIn("review", str(refused.exception).lower())
        self.assertNotIn("proof", self.task, "a refused ready keeps no proof for its card")
        packet = self.packet()
        self.named(older, packet)
        self.assertNotIn("fix-the-login-ab12", packet)
        self.assertNotIn("?artifact=", packet, "no web link known on this machine: only the files")

    def test_no_proof_yet_says_so_in_one_line_while_proof_is_on(self):
        from unittest import mock
        from shepherdr_task import review_proof
        self.publish()
        with mock.patch.object(review_proof, "asked", lambda s, t: True):
            packet = self.packet()
        [line] = [x for x in packet.split("\n") if "proof" in x.lower() and "No proof yet" in x]
        self.assertTrue(line.startswith("No proof yet: "), line)
        self.assertNotIn("The task's proof", packet)

    def test_with_proof_off_no_proof_adds_nothing(self):
        from unittest import mock
        from shepherdr_task import review_proof
        self.publish()
        with mock.patch.object(review_proof, "asked", lambda s, t: False):
            packet = self.packet()
        self.assertNotIn("No proof yet", packet)
        self.assertNotIn("The task's proof", packet)


# ---- layer 8: the ledger's read (docs/specs/layers/8-the-review-ledger.md) ------------------------------------------

def _ledger_task(**kw):
    """A worktree task with reviewer records and two rounds of its own, at commit h2. No worktree on disk: a round
    speaks for head only on it or on Herdr's own restack of it (moved_heads)."""
    t = {"id": 1, "title": "Fix the login", "state": "running", "mode": "worktree", "worktree": None,
         "review_records": True, "review_gate": True, "started": 100, "head": "h2",
         "set": {"review": "on", "review_rounds": 2}}
    t.update(kw)
    return t


def _round(head, verdict, n=1, at=200, **kw):
    """A reviewer's round as review_records writes it from its log."""
    return {"round": n, "result": "report", "text": "…", "head": head, "launch": f"L{n}", "verdict": verdict,
            "at": at, **kw}


class TheLedger(unittest.TestCase):
    """ledger(s, t, head): one read of what review says of a commit, its rounds and its reviewers (#832)."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import review_ledger
        self.L = review_ledger

    def ledger(self, t, head="h2", settings=None):
        s = Store([t])
        return self.L.ledger(s, t, head, settings=settings)

    def test_nothing_recorded(self):
        got = self.ledger(_ledger_task())
        self.assertTrue(got.on)
        self.assertEqual((got.allowed.n, got.used.code, got.left), (2, 0, 2))
        self.assertEqual(got.covers_head, "unreviewed")
        self.assertIsNone(got.record)
        self.assertFalse(got.launch_live)
        self.assertEqual((got.timing.value, got.timing.source), ("before_merge", "timing"))

    def test_review_off_is_off(self):
        got = self.ledger(_ledger_task(set={"review": "off"}, reviews=[_round("h2", "clear")]))
        self.assertEqual(got.covers_head, "off")
        self.assertFalse(got.on)
        self.assertEqual((got.timing.value, got.timing.source), ("off", "review"))

    def test_a_pass_and_a_must_fix_on_head(self):
        got = self.ledger(_ledger_task(reviews=[_round("h2", "clear")]))
        self.assertEqual((got.covers_head, got.used.code, got.left), ("passed", 1, 1))
        self.assertEqual((got.record.outcome, got.record.kind, got.record.head), ("passed", "code", "h2"))
        got = self.ledger(_ledger_task(reviews=[_round("h2", "must_fix")]))
        self.assertEqual((got.covers_head, got.used.code, got.left), ("must_fix", 1, 1))

    def test_a_round_on_an_older_commit_speaks_only_through_herdrs_restack(self):
        self.assertEqual(self.ledger(_ledger_task(reviews=[_round("h1", "clear")])).covers_head, "unreviewed")
        moved = _ledger_task(reviews=[_round("h1", "clear")], moved_heads=[{"from": "h1", "to": "h2"}])
        self.assertEqual(self.ledger(moved).covers_head, "passed")

    def test_no_verdict_is_no_result_and_uses_no_round(self):
        # #832: 5 reviewers ended on progress prose; a result with no verdict is never a pass or a must-fix
        got = self.ledger(_ledger_task(reviews=[_round("h2", None)]))
        self.assertEqual(got.covers_head, "unreviewed")
        self.assertEqual((got.used.code, got.used.no_verdict, got.left), (0, 1, 2))
        self.assertEqual(got.record.outcome, "no_verdict")

    def test_could_not_run_uses_no_round_and_never_reads_passed_or_must_fix(self):
        # a provider's refusal: its own state, with its words, and a re-send is the same attempt
        launches = [{"id": "L1", "sha": "h2", "at": 150, "state": "failed", "refused": True, "why": "an error",
                     "agent": "codex"},
                    {"id": "L2", "sha": "h2", "at": 160, "state": "failed", "refused": True, "why": "an error",
                     "agent": "codex"},   # the same refusal sent again: the same attempt
                    {"id": "L3", "sha": "h2", "at": 170, "state": "failed", "why": "sandbox", "agent": "claude"}]
        got = self.ledger(_ledger_task(review_launches=launches))
        self.assertEqual((got.covers_head, got.used.code, got.used.could_not_run, got.left), ("unreviewed", 0, 2, 2))
        self.assertEqual(got.reviewers[0]["state"], "failed")

    def test_a_workers_own_report_counts_as_today(self):
        # `reviewed --report` with no reviewer log: the worker's word, a round that passes, as before this layer
        rec = {"round": 1, "result": "report", "text": "nothing must be fixed", "head": "h2", "at": 200}
        got = self.ledger(_ledger_task(reviews=[rec]))
        self.assertEqual((got.covers_head, got.used.code, got.record.outcome), ("passed", 1, "reported"))

    def test_artifact_and_final_rounds_are_their_own_kinds(self):
        art = {"round": 1, "result": "report", "text": "…", "no_commit": True, "artifact": "a1", "at": 150,
               "verdict": "clear", "launch": "LA"}
        fin = _round("h2", "clear", n=2, final=True, at=300)
        got = self.ledger(_ledger_task(reviews=[art, _round("h2", "must_fix"), fin]))
        self.assertEqual((got.used.code, got.used.artifact, got.used.final, got.left), (1, 1, 1, 1))
        self.assertEqual([self.L.round_of(r).kind for r in (art, fin)], ["artifact", "final"])
        self.assertEqual(self.L.round_of(art).artifact, "a1")

    def test_two_slots_keep_two_verdicts_with_their_lens(self):
        rec = _round("h2", "must_fix", slots=[
            {"slot": 1, "agent": "codex", "outcome": "passed", "lens": "security"},
            {"slot": 2, "agent": "claude", "outcome": "must_fix",
             "findings": [{"id": "F1", "level": "blocker", "answer": {"how": "fixed", "by": "worker"}}]}])
        got = self.L.round_of(rec)
        self.assertEqual([(x.agent, x.outcome, x.lens) for x in got.slots],
                         [("codex", "passed", "security"), ("claude", "must_fix", None)])
        self.assertEqual(got.slots[1].findings, [{"id": "F1", "level": "blocker", "answer": {"how": "fixed", "by": "worker"}}])
        self.assertEqual(got.outcome, "must_fix")

    def test_risk_is_the_contracts_words_and_an_omitted_one_is_never_low(self):
        self.assertEqual(self.L.round_of(_round("h2", "clear", risk={"risky": True, "why": "x"})).risk, "high")
        self.assertEqual(self.L.round_of(_round("h2", "clear", risk={"risky": False})).risk, "medium")
        self.assertIsNone(self.L.round_of(_round("h2", "clear")).risk)
        self.assertEqual(self.L.round_of(_round("h2", "clear", risk="low")).risk, "low")

    def test_its_risk_and_must_fix_words_are_the_contracts(self):
        from shepherdr_task import protocol_gen
        self.assertEqual([x.value for x in self.L.Risk], [x.value for x in protocol_gen.Risk])
        self.assertEqual([x.value for x in self.L.MustFix], [x.value for x in protocol_gen.Level])
        from shepherdr_task.effective_settings import row
        for key in ("tasks.review_timing", "tasks.review_timing_low", "tasks.review_timing_medium",
                    "tasks.review_timing_high"):
            self.assertLessEqual({x.value for x in self.L.When}, {v for v, _ in row(key)["values"]}, key)

    def test_review_timing_and_review_by_risk(self):
        from shepherdr_task.effective_settings import Read
        d = {"everywhere": {"tasks": {"review_timing": "before_merge", "review_timing_high": "after_merge",
                                      "review_timing_low": "off"}}}
        risky = _ledger_task(reviews=[_round("h2", "clear", risk={"risky": True})])
        got = self.ledger(risky, settings=Read(d, "ok"))
        self.assertEqual((got.risk, got.timing.value, got.timing.source), ("high", "after_merge", "risk"))
        plain = _ledger_task(reviews=[_round("h2", "clear", risk={"risky": False})])
        got = self.ledger(plain, settings=Read(d, "ok"))   # medium is `usual`: the project's Review timing
        self.assertEqual((got.risk, got.timing.value, got.timing.source), ("medium", "before_merge", "timing"))
        unread = self.ledger(_ledger_task(), settings=Read(d, "ok"))   # no risk given: never read as low
        self.assertEqual((unread.risk, unread.timing.value), (None, "before_merge"))
        after = Read({"everywhere": {"tasks": {"review_timing": "after_merge"}}}, "ok")
        self.assertEqual(self.ledger(_ledger_task(), settings=after).timing.value, "after_merge")

    def test_allowed_says_where_it_came_from_and_each_grant(self):
        grants = [{"by": "person", "rounds": 1, "at": 300, "why": "one more"}]
        got = self.ledger(_ledger_task(review_rounds_added=1, round_grants=grants))
        self.assertEqual((got.allowed.n, got.allowed.rounds_by, got.allowed.on_by), (3, "task", "task"))
        self.assertEqual(got.allowed.grants, grants)

    def test_a_live_launch(self):
        self.assertTrue(self.ledger(_ledger_task(review_launches=[{"id": "L1", "sha": "h2", "at": 150,
                                                                   "state": "running"}])).launch_live)
        rnd = {"id": "rr-1", "sha": "h2", "state": "open", "at": 150,
               "slots": [{"slot": 1, "state": "passed"}, {"slot": 2, "state": "running"}]}
        self.assertTrue(self.ledger(_ledger_task(review_round=rnd)).launch_live)
        rnd = {**rnd, "slots": [{"slot": 1, "state": "passed"}, {"slot": 2, "state": "waiting"}]}
        self.assertFalse(self.ledger(_ledger_task(review_round=rnd)).launch_live)
        self.assertFalse(self.ledger(_ledger_task(review_launches=[{"id": "L1", "state": "recorded"}])).launch_live)

    def test_beside_todays_result(self):
        """Slice 1: covers_head agrees with landing.result for every shape (a round with no verdict too, since layer
        8's feedback fixes: it passes nothing in either)."""
        from shepherdr_task import landing
        shapes = {
            "none": ([], {}), "pass": ([_round("h2", "clear")], {}), "must fix": ([_round("h2", "must_fix")], {}),
            "older": ([_round("h1", "clear")], {}),
            "moved": ([_round("h1", "clear")], {"moved_heads": [{"from": "h1", "to": "h2"}]}),
            "fix then pass": ([_round("h1", "must_fix"), _round("h2", "clear", n=2, at=300)], {}),
            "before this run": ([_round("h2", "clear", at=50)], {}),
            "worker's word": ([{"round": 1, "result": "report", "head": "h2", "at": 200}], {}),
            "old pass": ([{"round": 1, "result": "pass", "head": "h2", "at": 200}], {}),
            "waived": ([_round("h2", "clear", waived=["claude"])], {}),
            "final must fix": ([_round("h2", "clear"), _round("h2", "must_fix", n=2, final=True, at=300)], {}),
            "off": ([_round("h2", "clear")], {"set": {"review": "off"}}),
            "no verdict": ([_round("h2", None)], {}),
        }
        differ = {}   # #832: no verdict is no result; layer 8's review round 1 made today's result agree
        for name, (reviews, kw) in shapes.items():
            t = _ledger_task(reviews=reviews, **kw)
            today = landing.result(Store([t]), t, "h2")
            got = self.ledger(t).covers_head
            self.assertEqual((today, got), differ.get(name, (today, today)), name)


class TheOneWriter(unittest.TestCase):
    """record(t, rnd): the only writer of a task's rounds, with the typed fields (#832)."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import review_ledger
        self.L = review_ledger

    def test_it_appends_and_stamps_the_kind(self):
        t = _ledger_task()
        got = self.L.record(t, _round("h2", "clear"))
        self.assertIs(t["reviews"][-1], got)
        self.assertEqual(got["kind"], "code")
        art = self.L.record(t, {"round": 2, "result": "report", "no_commit": True, "artifact": "a1", "at": 1})
        self.assertEqual(art["kind"], "artifact")

    def test_it_keeps_the_level_and_timing_it_ran_under(self):
        t = _ledger_task(set={"review": "on", "review_rounds": 2, "must_fix": "blocker"})
        got = self.L.record(t, _round("h2", "clear"), s=Store([t]))
        self.assertEqual((got["must_fix"], got["timing"]), ("blocker", "before_merge"))

    def test_a_word_outside_its_set_is_refused_and_nothing_is_written(self):
        for bad in ({"kind": "research"}, {"outcome": "pass"}, {"risk": "risky"}, {"timing": "later"},
                    {"must_fix": "huge"}):
            t = _ledger_task()
            with self.assertRaises(ValueError, msg=str(bad)):
                self.L.record(t, {**_round("h2", "clear"), **bad})
            self.assertNotIn("reviews", t)


class AnEndWaitsForALiveReviewer(unittest.TestCase):
    """Layer 2's must-add: a task's end, valid in every other way, is refused only while the ledger holds a live
    reviewer launch (open-under), and accepted once it is gone. The schema can't see a launch: the contract asks."""

    def test_a_merged_end_waits_for_the_launch(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import protocol
        with open(os.path.join(ROOT, "protocol", "fixtures", "review.json"), encoding="utf-8") as f:
            steps = json.load(f)["steps"]
        end = next(i for i, x in enumerate(steps) if x["message"]["id"] == "result:task:SHOP-8")
        live = {"task:SHOP-8": True}
        asked = []

        def launch_live(cid):
            asked.append(cid)
            return live.get(cid, False)

        book = protocol.Contract.load().conversations(launch_live=launch_live)
        for x in steps[:end]:
            book.take(x["message"], x.get("caller", x["message"].get("from")))
        msg = steps[end]["message"]
        self.assertEqual(book.take(msg, msg["from"]).refused, "open-under")
        self.assertEqual(book.state("task:SHOP-8"), "open")
        self.assertIn("task:SHOP-8", asked)
        live["task:SHOP-8"] = False
        self.assertEqual(book.take(msg, msg["from"]).expect, "accepted")
        self.assertEqual(book.state("task:SHOP-8"), "closed")
