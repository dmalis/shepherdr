"""Friction loop, slice 1 (#94): every report of a problem in Shepherdr is kept. shepherdr-task feedback saves a report
before anyone is told, keeps it with no Assistant running, gives new problems an id that keeps negations and every
script's words (an old row still takes its own line), records only from a space with Feedback offers on, keeps the
first report's space as the origin, reads without writing, keeps an unreadable record aside and lets nothing undecided
expire. A throwaway store and settings file; hc and gh are faked, nothing is sent or filed. Made-up names only."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import contextlib
import fcntl
import inspect
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)
sys.dont_write_bytecode = True

import shepherdr_task.cli as cli  # noqa: E402
import shepherdr_task.feedback as fb  # noqa: E402
import shepherdr_task.launch as launch  # noqa: E402
import shepherdr_task.news as news  # noqa: E402
import shepherdr_task.settings as settings  # noqa: E402

DAY = 24 * 3600000
TASK = {"labels": {"shepherdr.task": "dev#7", "shepherdr.task.space": "sp1", "shepherdr.agent": "codex"}, "name": "shep-7-fix"}


class World(unittest.TestCase):
    """A throwaway store and settings file, a task agent in sp1, Assistants in sp1 and sp2; hc, gh and news faked."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="feedback-found-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = os.path.join(self.dir, "shepherdr.json")
        self.state = os.path.join(self.dir, ".feedback.json")
        self.held, self.gh, self.queued = [], [], []
        self.caller = TASK
        self.assistants = {"sp1": "t5", "sp2": "t6"}
        self.settings({"here": "vm-test"})
        with open(os.path.join(self.dir, "dev.json"), "w") as f:
            json.dump({"prefix": "SHEP", "tasks": [{"id": 7, "title": "Fix login"}]}, f)

        def run(args, **_):
            self.gh.append(args)
            if args[1:3] == ["issue", "list"]:
                return subprocess.CompletedProcess(args, 0, "[]", "")
            if "--body-file" in args:
                with open(args[args.index("--body-file") + 1]) as f:
                    self.body = f.read()
                return subprocess.CompletedProcess(args, 0, "https://github.com/acme/shep/issues/42\n", "")
            return subprocess.CompletedProcess(args, 1, "", "unexpected")

        space = lambda: (self.caller.get("labels") or {}).get("shepherdr.task.space") or (self.caller.get("labels") or {}).get("shepherdr.space")
        for target, name, value in [
            (settings, "SETTINGS", self.file), (fb, "STATE", self.state), (fb, "STORE", self.dir),
            (fb, "me", lambda: (("t9" if self.caller else None), self.caller)), (fb, "run", run),
            (fb, "cli_version", lambda agent: "0.9.1"), (fb, "private_words", lambda: ["Jane Doe", "Jane"]),
            (fb, "shepherdr_version", lambda: "3.2.22"), (fb, "own_core_check", lambda: None),
            (launch, "caller_space", space), (launch, "coordinator_in", lambda sp: self.assistants.get(sp)),
            (fb, "queue_news", self.hand_off), (news, "hold", lambda to, text, how="send", task=None: self.queued.append((to, text, how))),
        ]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def hand_off(self, to, text):
        """The background _hold-news: holds the news (faked), then marks its problem told, as the real one does."""
        self.held.append((to, text))
        fb.hold_news(to, text)

    def settings(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)

    def say(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["shepherdr-task", "feedback", *argv]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = cli.main()
        return code, out.getvalue()

    def listed(self):
        code, out = self.say("--list", "--all", "--json")
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def seed(self, problems):
        with open(self.state, "w") as f:
            json.dump({"problems": problems}, f)

    def raw(self):
        with open(self.state, "rb") as f:
            return f.read()

    def post(self, key, *draft):
        """As an Assistant: --file writes the draft (slice 4: nothing posted), the person's yes to it in chat, then
        the post of that revision. -> (code, out) of the post."""
        self.caller = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.agent": "claude"}, "name": "assistant"}
        code, out = self.say("--key", key, "--file", *draft, "--json")
        self.assertEqual(code, 0, out)
        rev = str(json.loads(out)["draft"]["rev"])
        self.assertEqual(self.say("--key", key, "--approve", rev, "--by", "chat")[0], 0)
        return self.say("--key", key, "--file", "--rev", rev)



class Kept(World):
    # ---- kept ---------------------------------------------------------------------------------

    def test_a_report_with_no_assistant_is_kept(self):
        self.assistants = {}
        code, out = self.say("The Accept card shows an empty diff", "--details", "Expected its 3 files.",
                             "--fix", "Show the diff's files", "--kind", "bug")
        self.assertEqual(code, 0, out)
        self.assertIn("kept", out)
        self.assertEqual(self.held, [])
        (p,) = self.listed()
        self.assertEqual((p["state"], p["line"], p["space"], p["count"], p["fix"], p["kind"]),
                         ("found", "The Accept card shows an empty diff", "sp1", 1, "Show the diff's files", "bug"))
        self.assertEqual(p["id"], p["key"])
        (r,) = p["reports"]
        self.assertEqual({k: r[k] for k in ("space", "machine", "from", "line", "details")},
                         {"space": "sp1", "machine": "vm-test", "from": {"task": "Fix login"},
                          "line": "The Accept card shows an empty diff", "details": "Expected its 3 files."})
        # an Assistant starts later: the next report tells it, once
        self.assistants = {"sp1": "t5"}
        self.say("The Accept card shows an empty diff")
        self.assertEqual(len(self.held), 1)
        self.assertEqual(self.listed()[0]["state"], "told")

    def test_a_repeat_adds_a_report_and_sends_news_once(self):
        self.say("Status lines vanish after a restart", "--details", "First time.")
        code, out = self.say("status lines vanish after the restart", "--details", "Second time.")
        self.assertIn("already has this one", out)
        self.assertEqual(len(self.held), 1)
        self.assertEqual(self.held[0][0], "t5")
        (p,) = self.listed()
        self.assertEqual(p["count"], 2)
        self.assertEqual([r["details"] for r in p["reports"]], ["First time.", "Second time."])
        self.assertEqual([r["line"] for r in p["reports"]], ["Status lines vanish after a restart", "status lines vanish after the restart"])

    def test_saved_before_told(self):
        """The news goes out only once the report is on disk."""
        seen = []
        with mock.patch.object(fb, "queue_news", lambda to, text: seen.append(json.loads(self.raw()))):
            self.say("Status lines vanish after a restart")
        (d,) = seen
        (p,) = d["problems"].values()
        self.assertEqual((p["state"], len(p["reports"])), ("telling", 1))

    def test_a_send_that_fails_keeps_the_report(self):
        def boom(to, text):
            raise OSError("no fork")
        with mock.patch.object(fb, "queue_news", boom):
            code, out = self.say("Status lines vanish after a restart")
        self.assertEqual(code, 0, out)
        self.assertIn("Kept", out)
        self.assertEqual(self.listed()[0]["state"], "found")

    def test_a_declined_one_keeps_counting(self):
        self.say("Status lines vanish after a restart")
        self.caller = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "name": "assistant"}
        self.say("--key", self.listed()[0]["key"], "--no")
        self.caller = TASK
        self.assertIn("said no", self.say("Status lines vanish after a restart")[1])
        (p,) = self.listed()
        self.assertEqual((p["state"], p["count"]), ("declined", 2))
        self.assertEqual(len(self.held), 1)

    # ---- identity -----------------------------------------------------------------------------

    def test_not_after_a_declined_old_row_is_a_new_problem(self):
        old = fb.key_of("Reply context is shown")
        self.assertEqual(old, fb.key_of("Reply context is not shown"))  # upstream's collision, pinned
        self.seed({old: {"line": "Reply context is shown", "state": "declined", "at": fb.now(), "space": "sp1"}})
        code, out = self.say("Reply context is not shown")
        self.assertIn("Sent to your Assistant", out)
        rows = {r["line"]: r for r in self.listed()}
        self.assertEqual(rows["Reply context is shown"]["state"], "declined")
        self.assertEqual(rows["Reply context is not shown"]["state"], "told")
        self.assertNotEqual(rows["Reply context is not shown"]["key"], old)
        self.assertEqual(len(self.held), 1)

    def test_a_second_japanese_line_after_a_declined_first_is_a_new_problem(self):
        a, b = "返信の吹き出しに元のメッセージが出ない", "タスクの状態が再起動で消える"
        self.assertEqual(fb.key_of(a), fb.key_of(b))  # upstream keeps ASCII words only: both are the empty key
        self.seed({fb.key_of(a): {"line": a, "state": "declined", "at": fb.now(), "space": "sp1"}})
        self.assertIn("Sent to your Assistant", self.say(b)[1])
        rows = {r["line"]: r for r in self.listed()}
        self.assertEqual((rows[a]["state"], rows[b]["state"]), ("declined", "told"))
        self.assertNotEqual(fb.id_of(a), fb.id_of(b))

    def test_an_old_row_still_takes_a_report_of_its_own_line(self):
        line = "Status lines vanish after a restart"
        old = fb.key_of(line)
        self.seed({old: {"line": line, "state": "told", "at": fb.now(), "space": "sp1", "details": "Upstream's words.", "by": "SHEP-7"}})
        self.assertIn("already has this one", self.say("status lines vanish after the restart")[1])
        (p,) = self.listed()
        self.assertEqual((p["key"], p["id"], p["count"]), (old, old, 2))
        self.assertEqual([r.get("details") for r in p["reports"]], ["Upstream's words.", None])

    def test_negations_and_words_without_letters(self):
        self.assertNotEqual(fb.id_of("Reply context is shown"), fb.id_of("Reply context isn't shown"))
        self.assertEqual(fb.id_of("Reply context isn't shown"), fb.id_of("reply context is NOT shown"))
        self.assertEqual(fb.id_of("Reply context doesn’t show"), fb.id_of("Reply context does not show"))
        self.assertNotEqual(fb.id_of("it is"), fb.id_of("is it"))  # no telling word: the line as written

    # ---- spaces -------------------------------------------------------------------------------

    def test_a_report_from_a_space_with_offers_off_is_not_recorded(self):
        self.settings({"spaces": {"sp1": {"agents": {"feedback": False}}}})
        code, out = self.say("Status lines vanish after a restart")
        self.assertIn("off in Settings", out)
        self.assertFalse(os.path.exists(self.state))
        self.assertEqual(self.held, [])

    def test_a_web_report_with_space_of_a_space_with_offers_off_is_not_recorded(self):
        """The web app has no terminal: it names the space. Off there wins over Everywhere's on."""
        self.caller = {}
        self.settings({"everywhere": {"agents": {"feedback": True}}, "spaces": {"sp2": {"agents": {"feedback": False}}}})
        code, out = self.say("Status lines vanish after a restart", "--space", "sp2")
        self.assertIn("off in Settings", out)
        self.assertFalse(os.path.exists(self.state))
        # on there: kept, with that space
        code, out = self.say("Status lines vanish after a restart", "--space", "sp3")
        self.assertEqual(self.listed()[0]["space"], "sp3")

    def test_a_caller_in_a_space_cant_name_another(self):
        code, out = self.say("Status lines vanish after a restart", "--space", "sp2")
        self.assertEqual(code, 1)
        self.assertIn("your own space", out)
        self.assertFalse(os.path.exists(self.state))

    def test_a_second_spaces_report_keeps_the_first_as_origin(self):
        self.say("Status lines vanish after a restart")
        self.caller = {"labels": {"shepherdr.task": "dev#7", "shepherdr.task.space": "sp2"}, "name": "shep-7-fix"}
        self.say("Status lines vanish after a restart")
        (p,) = self.listed()
        self.assertEqual(p["space"], "sp1")
        self.assertEqual([r["space"] for r in p["reports"]], ["sp1", "sp2"])
        # the person's No said in the second space keeps the origin too
        self.caller = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp2"}, "name": "assistant"}
        self.say("--key", p["key"], "--no")
        self.assertEqual(self.listed()[0]["space"], "sp1")

    # ---- read and kept ------------------------------------------------------------------------

    def test_list_all_changes_nothing_on_disk(self):
        self.assistants = {}
        self.say("Status lines vanish after a restart")
        old = {fb.key_of("Ready hangs"): {"line": "Ready hangs", "state": "told", "at": fb.now() - 100 * DAY}}
        with open(self.state) as f:
            d = json.load(f)
        d["problems"].update(old)
        with open(self.state, "w") as f:
            json.dump(d, f)
        before, mtime = self.raw(), os.stat(self.state).st_mtime_ns
        os.remove(self.state + ".lock")
        self.assertEqual(len(self.listed()), 2)
        self.say("--list")  # upstream's list, in this space: read only too
        self.assertEqual((self.raw(), os.stat(self.state).st_mtime_ns), (before, mtime))
        self.assertFalse(os.path.exists(self.state + ".lock"))
        # a store nobody may write to still reads
        os.chmod(self.dir, stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(os.chmod, self.dir, stat.S_IRWXU)
        self.assertEqual(len(self.listed()), 2)

    def test_a_corrupt_record_is_kept_aside_not_overwritten(self):
        with open(self.state, "w") as f:
            f.write('{"problems": {"abc": {"line": "half a wr')
        code, out = self.say("--list", "--all", "--json")
        self.assertEqual(code, 1)
        self.assertIn("can't be read", out)
        self.assertEqual(self.raw(), b'{"problems": {"abc": {"line": "half a wr')
        self.say("Status lines vanish after a restart")
        (aside,) = [n for n in os.listdir(self.dir) if n.startswith(".feedback.json.bad-")]
        with open(os.path.join(self.dir, aside)) as f:
            self.assertEqual(f.read(), '{"problems": {"abc": {"line": "half a wr')
        self.assertEqual([p["line"] for p in self.listed()], ["Status lines vanish after a restart"])

    def test_nothing_undecided_expires(self):
        long_ago = fb.now() - 100 * DAY
        self.seed({fb.key_of("Ready hangs"): {"line": "Ready hangs", "state": "told", "at": long_ago, "details": "Kept words."},
                   fb.key_of("Offered once"): {"line": "Offered once", "state": "offered", "at": long_ago},
                   fb.key_of("Said no long ago"): {"line": "Said no long ago", "state": "declined", "at": long_ago,
                                                   "details": "Old words.", "space": "sp1"}})
        self.say("Status lines vanish after a restart")  # any write
        rows = {r["line"]: r for r in self.listed()}
        self.assertEqual(set(rows), {"Ready hangs", "Offered once", "Said no long ago", "Status lines vanish after a restart"})
        self.assertEqual(rows["Ready hangs"]["details"], "Kept words.")
        # a No's report text goes after 90 days; its line, state and id stay, so it is still a No
        no = rows["Said no long ago"]
        self.assertEqual((no["state"], no.get("details")), ("declined", None))
        self.assertIn("said no", self.say("Said no long ago")[1])

    def test_an_upstream_shaped_record_reads_unchanged(self):
        k1, k2 = fb.key_of("Ready refuses a reviewed commit"), fb.key_of("Status lines vanish")
        upstream = {k1: {"line": "Ready refuses a reviewed commit", "state": "told", "at": fb.now(), "space": "sp1",
                         "details": "It said no round.", "agent": "codex", "by": "SHEP-7"},
                    k2: {"line": "Status lines vanish", "state": "filed", "at": fb.now(), "url": "https://github.com/acme/shep/issues/9"}}
        self.seed(upstream)
        before = self.raw()
        rows = {r["key"]: r for r in self.listed()}
        self.assertEqual({k: {f: v for f, v in r.items() if f not in ("id", "key")} for k, r in rows.items()}, upstream)
        self.assertEqual((rows[k1]["id"], rows[k2]["id"]), (k1, k2))
        self.assertEqual(json.loads(self.say("--list", "--json")[1]), [{"key": k1, **upstream[k1]}])
        # an answer that changes nothing writes nothing
        # not a report: an agent's --key alone shows it (fec2b4e882), nothing changes, nothing is written
        self.assertIn(f"{k2}  filed  Status lines vanish\nIssue: https://github.com/acme/shep/issues/9", self.say("--key", k2)[1])
        self.assertEqual(self.raw(), before)

    def test_the_reporters_fix_is_kept_and_filing_files_the_assistants(self):
        """A report's --fix is kept with the problem; what is filed stays what the Assistant gives --file (after the
        person's Edit first), never a later report's words."""
        self.say("Status lines vanish after a restart", "--fix", "First suggestion")
        self.say("Status lines vanish after a restart", "--fix", "Second suggestion")
        self.assertEqual(self.listed()[0]["fix"], "Second suggestion")
        code, out = self.post(self.listed()[0]["key"], "--new", "--fix", "First suggestion")
        self.assertIn("Filed:", out)
        self.assertIn("## Suggested fix\n\nFirst suggestion", self.body)
        self.assertNotIn("Second suggestion", self.body)
        self.assertIn("Already filed", self.say("--key", self.listed()[0]["key"], "--file", "--new")[1])
        self.caller = TASK
        code, out = self.say("Ready hangs", "--fix", "Never in the issue")
        self.post(fb.id_of("Ready hangs"), "--new")
        self.assertIn("## Suggested fix\n\n_Not known._", self.body)
        (p, q) = self.listed()
        self.assertEqual((p["state"], p["count"], q["state"]), ("filed", 2, "filed"))

    def test_a_report_while_filing_is_kept_when_filing_fails(self):
        self.say("Status lines vanish after a restart")
        key = self.listed()[0]["key"]
        self.caller = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "name": "assistant"}
        self.say("--key", key, "--file", "--new")  # the draft (slice 4), then the yes in chat
        self.say("--key", key, "--approve", "1", "--by", "chat")

        def gh(args, **_):
            if args[1:3] == ["issue", "create"]:
                self.caller, keep = TASK, self.caller
                try:
                    self.say("Status lines vanish after a restart", "--details", "Meanwhile.")
                finally:
                    self.caller = keep
            return subprocess.CompletedProcess(args, 1, "", "HTTP 502")
        with mock.patch.object(fb, "run", gh):
            code, out = self.say("--key", key, "--file", "--rev", "1")
        self.assertIn("Couldn't tell whether it was posted", out)  # a 502: nobody knows (slice 4), never posted again
        (p,) = self.listed()
        self.assertEqual((p["state"], p["count"], p["post"]["state"]), ("told", 2, "unsure"))
        self.assertEqual(p["reports"][-1]["details"], "Meanwhile.")


class KeptToo(World):
    """The cases the first review found: none of them may lose or merge a report."""

    def test_every_report_is_kept_however_many(self):
        self.assistants = {}
        for i in range(130):
            self.say("Status lines vanish after a restart", "--details", f"Report {i}.")
        (p,) = self.listed()
        self.assertEqual((p["count"], len(p["reports"])), (130, 130))
        self.assertEqual([r["details"] for r in p["reports"]], [f"Report {i}." for i in range(130)])

    def test_equivalent_words_find_an_old_filed_row(self):
        """Upstream keyed "can't" and "can not" apart; the new id doesn't, so the old filed row is found, keeping its key."""
        old = fb.key_of("Can't send a reply")
        self.assertNotEqual(old, fb.key_of("Can not send a reply"))
        self.seed({old: {"line": "Can't send a reply", "state": "filed", "at": fb.now(), "url": "https://github.com/acme/shep/issues/9"}})
        self.assertIn("Already filed", self.say("Can not send a reply")[1])
        self.caller = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "name": "assistant"}
        self.assertIn("Already filed", self.say("Can not send a reply")[1])
        self.assertEqual(self.gh, [])
        (p,) = self.listed()
        self.assertEqual((p["key"], p["count"]), (old, 3))
        # a declined old row the same way keeps its No
        no = fb.key_of("The page doesn't load")
        self.seed({no: {"line": "The page doesn't load", "state": "declined", "at": fb.now()}})
        self.caller = TASK
        self.assertIn("said no", self.say("The page does not load")[1])

    def test_a_filing_or_no_wins_over_an_undecided_equivalent_row(self):
        """Two old rows say the same in other words: the filed one, or the declined one, is the problem."""
        for decided in ("filed", "declined"):
            a, b = fb.key_of("Can't send reply"), fb.key_of("Can not send reply")
            self.seed({a: {"line": "Can't send reply", "state": decided, "at": fb.now(), "url": "https://github.com/acme/shep/issues/9"},
                       b: {"line": "Can not send reply", "state": "told", "at": fb.now() - 13 * 3600000}})
            for caller in (TASK, {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}, "name": "assistant"}):
                self.caller = caller
                out = self.say("Can not send reply")[1]
                self.assertIn("Already filed" if decided == "filed" else "said no", out)
            self.assertEqual(self.held, [])

    def test_words_keep_their_marks(self):
        """Devanagari vowel signs are marks: "wrong data" and "wrong date" stay two problems, and composed and
        decomposed accents are one."""
        a, b = "रिपोर्ट में डेटा गलत है", "रिपोर्ट में डेट गलत है"
        self.assertNotEqual(fb.id_of(a), fb.id_of(b))
        self.assertEqual(fb.id_of("Café menu is empty"), fb.id_of("Café menu is empty"))
        self.seed({fb.key_of(a): {"line": a, "state": "declined", "at": fb.now()}})
        self.assertIn("Sent to your Assistant", self.say(b)[1])

    def test_a_hand_off_that_never_held_the_news_is_sent_again(self):
        """The background hand-off died before holding the news: the problem stays telling, a repeat soon after
        sends nothing more, and one after TELLING_MS sends it again; a held one is told."""
        died = []
        with mock.patch.object(fb, "queue_news", lambda to, text: died.append(to)):
            self.say("Status lines vanish after a restart")
            self.assertIn("already has this one", self.say("Status lines vanish after a restart")[1])
        self.assertEqual((died, self.listed()[0]["state"]), (["t5"], "telling"))
        with mock.patch.object(fb, "TELLING_MS", -1):  # its time is up
            self.assertIn("Sent to your Assistant", self.say("Status lines vanish after a restart")[1])
        self.assertEqual((len(self.held), self.listed()[0]["state"]), (1, "told"))
        self.assertEqual(len(self.queued), 1)
        self.assertIn("already has this one", self.say("Status lines vanish after a restart")[1])

    def test_the_hold_news_command_marks_it_told(self):
        """shepherdr-task _hold-news, what queue_news starts in the background: holds, then marks told."""
        with mock.patch.object(fb, "queue_news", lambda to, text: self.held.append((to, text))):
            self.say("Status lines vanish after a restart")
        self.assertEqual(self.listed()[0]["state"], "telling")
        (to, text), = self.held
        with mock.patch.object(sys, "argv", ["shepherdr-task", "_hold-news", to, text]):
            cli.main()
        self.assertEqual((self.queued, self.listed()[0]["state"]), ([(to, text, "news")], "told"))

    def test_dry_run_records_nothing_while_off(self):
        self.settings({"spaces": {"sp1": {"agents": {"feedback": False}}}})
        self.assertIn("off in Settings", self.say("Status lines vanish after a restart", "--dry-run")[1])
        self.assertFalse(os.path.exists(self.state))
        with open(self.state, "w") as f:
            f.write("{not json")
        self.assertIn("off in Settings", self.say("Status lines vanish after a restart")[1])
        self.assertEqual(self.raw(), b"{not json")  # not moved aside: nothing was going to be written
        self.assertEqual([n for n in os.listdir(self.dir) if ".bad-" in n], [])


class Pins(unittest.TestCase):
    """The upstream seams this patch relies on (#94): their names and arguments."""

    def test_names_and_arguments(self):
        self.assertEqual(list(inspect.signature(fb.key_of).parameters), ["line"])
        self.assertEqual(list(inspect.signature(fb.redact).parameters), ["text", "private"])
        self.assertEqual(fb.key_of("Ready refuses a reviewed commit"), fb.key_of("ready refuses the reviewed commit"))
        self.assertRegex(fb.key_of("Ready refuses a reviewed commit"), r"^[0-9a-f]{10}$")
        self.assertTrue(callable(fb.problems().__enter__))
        self.assertEqual(fb.STATE, os.path.join(fb.STORE, ".feedback.json"))

    def test_the_record_is_written_under_its_lock(self):
        d = tempfile.mkdtemp(prefix="feedback-lock-")
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(fb, "STATE", os.path.join(d, ".feedback.json")):
            with fb.problems() as ps:
                with open(fb.STATE + ".lock", "a") as lock:
                    with self.assertRaises(OSError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                ps["x"] = {"line": "x"}
            self.assertEqual(fb.read_problems(), {"x": {"line": "x"}})

    def test_the_commands_keep_their_flags(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["shepherdr-task", "feedback", "--help"]), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit):
            cli.main()
        out = types.SimpleNamespace(stdout=out.getvalue())
        for flag in ("--list", "--file", "--no", "--key", "--details", "--fix", "--kind", "--all", "--space", "--json", "--dry-run", "--comment", "--new"):
            self.assertIn(flag, out.stdout, flag)


if __name__ == "__main__":
    unittest.main()
