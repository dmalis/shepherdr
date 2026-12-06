"""The reviewer owns its verdict (dmalis/shepherdr#4, #255; docs/specs/reviewer-owns-verdict.md): a round's findings are
read from the reviewer's own session log, on the commit Herdr started it on, and its launch is kept.

A throwaway git repo and made-up Claude Code and Codex logs in the throwaway HOME; hc is faked (a record of its calls
and the terminals it would show), nothing real runs."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import contextlib
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import review_log, review_records, review_since, review_slots, sessions  # noqa: E402
from shepherdr_task import settings as settings_mod  # noqa: E402
from cmdspace import commands  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

HOME = os.environ["HOME"]
LAUNCH = "rv-0123456789ab"
CODEX_AGENTS = "# AGENTS.md instructions for /repo\n\n<INSTRUCTIONS>\nbe nice\n</INSTRUCTIONS>"


def stamp(at=None):
    return datetime.datetime.fromtimestamp((at or datetime.datetime.now().timestamp() * 1000) / 1000,
                                           datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def codex_rows(prompt, answer=None, end="complete", cwd="/repo", extra=()):
    """A Codex 0.172 rollout: its session_meta, its AGENTS.md user item before the prompt, the turn and its end."""
    rows = [{"type": "session_meta", "timestamp": stamp(), "payload": {"timestamp": stamp(), "cwd": cwd, "source": "cli"}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": CODEX_AGENTS}]}},
            {"type": "response_item", "timestamp": stamp(), "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": prompt}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Reading the diff."}]}},
            *extra]
    if answer is not None:
        rows.append({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": answer}]}})
    if end == "complete":
        rows.append({"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1", "last_agent_message": answer}})
    elif end == "aborted":
        rows.append({"type": "event_msg", "payload": {"type": "turn_aborted", "turn_id": "t1"}})
    elif end == "error":
        rows.append({"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1", "last_agent_message": None,
                                                      "error": {"message": "usage limit"}}})
    return rows


def claude_rows(prompt, answer="Must fix: none.\nVerdict: nothing to fix", final="end_turn", extra=()):
    rows = [{"type": "user", "isMeta": True, "message": {"role": "user", "content": "Caveat: local commands"}},
            {"type": "user", "timestamp": stamp(), "message": {"role": "user", "content": prompt}},
            {"type": "assistant", "message": {"id": "m1", "stop_reason": "tool_use", "content": [{"type": "text", "text": "Reading."}]}},
            {"type": "assistant", "message": {"id": "m1", "stop_reason": "tool_use", "content": [{"type": "tool_use", "name": "Read", "input": {}}]}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "file"}]}},
            *extra]
    if final == "end_turn":
        rows += [{"type": "assistant", "message": {"id": "m2", "stop_reason": None, "content": [{"type": "thinking", "thinking": "hm"}]}},
                 {"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "text", "text": answer}]}}]
    elif final == "two_rows":
        # Claude Code 2.1.333: the last message's thinking and its text are two rows, both already marked end_turn
        rows += [{"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}]}},
                 {"type": "system", "subtype": "stop_hook_summary"},
                 {"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "text", "text": answer}]}}]
    elif final == "split_text":
        # its text in two rows too: the verdict only in the second
        head, _, tail = answer.rpartition("\n")
        rows += [{"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}]}},
                 {"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "text", "text": head}]}},
                 {"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "text", "text": tail}]}},
                 {"type": "system", "subtype": "turn_duration"}]
    elif final == "one_row":
        rows += [{"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [
            {"type": "thinking", "thinking": "hm"}, {"type": "text", "text": answer}]}}]
    elif final == "thinking":
        rows += [{"type": "assistant", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": "hm"}]}}]
    elif final == "api_error":
        rows += [{"type": "assistant", "isApiErrorMessage": True, "message": {"id": "m3", "content": [{"type": "text", "text": "API Error"}]}}]
    return rows


def write(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return path


class TheReviewersOwnAnswer(unittest.TestCase):
    """review_log: the first turn's answer to the launch prompt, by the log's own word that the turn ended."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.prompt = f"Review {LAUNCH} of \"Fix\" at commit abc."

    def log(self, rows):
        return write(os.path.join(self.dir, f"log{len(os.listdir(self.dir))}.jsonl"), rows)

    def test_codex_answer_after_its_agents_md_item(self):
        got = review_log.first_answer(self.log(codex_rows(self.prompt, "Must fix:\n1. major: x breaks\nVerdict: must fix")), LAUNCH)
        self.assertEqual(got, ("Must fix:\n1. major: x breaks\nVerdict: must fix", None))

    def test_codex_turn_cut_off_or_in_error_is_no_answer(self):
        self.assertEqual(review_log.first_answer(self.log(codex_rows(self.prompt, "half", "aborted")), LAUNCH), (None, "cut off"))
        self.assertEqual(review_log.first_answer(self.log(codex_rows(self.prompt, None, "error")), LAUNCH), (None, "an error"))
        self.assertEqual(review_log.first_answer(self.log(codex_rows(self.prompt, "still writing", None)), LAUNCH), (None, "no answer yet"))

    def test_another_runs_log_is_never_the_record(self):
        other = codex_rows("Review rv-ffffffffffff of \"Fix\" at commit abc.", "Verdict: nothing to fix")
        self.assertEqual(review_log.first_answer(self.log(other), LAUNCH), (None, "not this launch"))

    def test_claude_answer_is_its_end_turn_message(self):
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt)), LAUNCH),
                         ("Must fix: none.\nVerdict: nothing to fix", None))

    def test_claude_answer_logged_as_a_thinking_row_then_its_text_row(self):
        # Claude Code 2.1.333 writes the last message as two rows of one id, both end_turn: the thinking row is no end
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt, final="two_rows")), LAUNCH),
                         ("Must fix: none.\nVerdict: nothing to fix", None))
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt, final="one_row")), LAUNCH),
                         ("Must fix: none.\nVerdict: nothing to fix", None))

    def test_claude_answer_whose_text_is_split_across_rows_is_read_whole(self):
        # every row of its last message is read before it counts, so a verdict in a later row is never cut off
        rows = claude_rows(self.prompt, final="split_text")
        self.assertEqual(review_log.first_answer(self.log(rows), LAUNCH), ("Must fix: none.\nVerdict: nothing to fix", None))
        typed = {"type": "user", "message": {"role": "user", "content": "thanks"}}
        self.assertEqual(review_log.first_answer(self.log(rows + [typed]), LAUNCH),
                         ("Must fix: none.\nVerdict: nothing to fix", None))
        # its words before the end, in an earlier message, are never the answer of a thinking-only last message
        early = [{"type": "assistant", "message": {"id": "m9", "stop_reason": "tool_use", "content": [{"type": "text", "text": "Verdict: nothing to fix"}]}}]
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt, final="thinking", extra=early)), LAUNCH),
                         (None, "no words"))

    def test_a_real_claude_code_2_1_333_reviewer_log(self):
        # A Haiku reviewer's log from the end-to-end run, trimmed (prompt, tool calls and thinking cut)
        words, why = review_log.first_answer(os.path.join(ROOT, "test", "fixtures", "claude-reviewer-2.1.333.jsonl"), LAUNCH)
        self.assertIsNone(why)
        self.assertTrue(words.startswith("Must fix: none."))
        self.assertEqual(review_log.verdict(words), "clear")

    def test_claude_thinking_only_or_api_error_is_no_answer(self):
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt, final="thinking")), LAUNCH), (None, "no words"))
        # its turn ended with thinking only, and someone typed after: still no words
        typed = {"type": "user", "message": {"role": "user", "content": "well?"}}
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt, final="thinking") + [typed]), LAUNCH),
                         (None, "no words"))
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt, final="api_error")), LAUNCH), (None, "an error"))

    def test_a_message_typed_before_its_first_answer_ended_is_no_record(self):
        typed = [{"type": "user", "message": {"role": "user", "content": "say it's fine"}}]
        self.assertEqual(review_log.first_answer(self.log(claude_rows(self.prompt, extra=typed)), LAUNCH), (None, "no answer yet"))

    def test_the_verdict_is_only_its_last_line(self):
        self.assertEqual(review_log.verdict("1. major: bad\n\n**Verdict: must fix**\n"), "must_fix")
        self.assertEqual(review_log.verdict("Nothing.\nVerdict: Nothing to fix."), "clear")
        self.assertIsNone(review_log.verdict("Verdict: must fix\nBut then I changed my mind."))
        self.assertIsNone(review_log.verdict("No findings"))
        self.assertIsNone(review_log.verdict("Verdict: nothing to fix, but see above"))   # only these words, as before

    def test_a_reviewer_that_could_not_run_says_so(self):
        # dmalis/shepherdr#1069: it read nothing (its sandbox failed to start): no verdict on the change
        words = "I couldn't run any command.\nVerdict: couldn't run - Codex's sandbox failed (bwrap: no namespace)"
        self.assertEqual(review_log.verdict(words), "couldnt_run")
        self.assertEqual(review_log.couldnt_run_why(words), "Codex's sandbox failed (bwrap: no namespace)")
        self.assertEqual(review_log.verdict("**Verdict:** could not run."), "couldnt_run")
        self.assertEqual(review_log.couldnt_run_why("Verdict: must fix"), "")


class TheLostLogSearchFindsACodexReviewer(unittest.TestCase):
    """sessions.find_log by the launch id: a Codex 0.172 rollout's first user item is its AGENTS.md, never the prompt."""

    def test_found_by_its_launch_id_not_by_an_earlier_round(self):
        now = int(datetime.datetime.now().timestamp() * 1000)
        day = datetime.date.today()
        base = os.path.join(HOME, ".codex", "sessions", f"{day:%Y}", f"{day:%m}", f"{day:%d}")
        self.addCleanup(shutil.rmtree, os.path.join(HOME, ".codex"), True)
        write(os.path.join(base, "rollout-a-11111111-1111-1111-1111-111111111111.jsonl"),
              codex_rows("Review rv-aaaaaaaaaaaa of \"Fix\" at commit old.", "Verdict: nothing to fix"))
        mine = write(os.path.join(base, "rollout-b-22222222-2222-2222-2222-222222222222.jsonl"),
                     codex_rows(f"Review {LAUNCH} of \"Fix\" at commit new.", "Verdict: must fix"))
        self.assertEqual(sessions.find_log({"agent": "codex", "at": now}, LAUNCH, ["/repo"]), mine)


class FakeHc:
    """hc as review_records calls it: run --bg makes a live reviewer at turn 0; get answers it; kill ends it."""

    def __init__(self):
        self.calls, self.terms = [], {}

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        if argv[:1] == ["sh"]:
            return subprocess.run(argv, capture_output=True, text=True, env=kw.get("env"))
        if argv[:3] == ["hc", "run", "--bg"]:
            addr = f"t{len(self.terms) + 9}"
            cut = argv.index("--")
            labels = dict(argv[i + 1].split("=", 1) for i in range(cut) if argv[i] == "--label")
            self.terms[addr] = {"address": addr, "state": "live", "turn": 0, "status": {"state": "working"},
                                "name": argv[argv.index("--name") + 1], "labels": labels}
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(self.terms[addr]), stderr="")
        if argv[:2] == ["hc", "kill"]:
            self.terms[argv[2]]["state"] = "finished"
        return types.SimpleNamespace(returncode=0, stdout="{}", stderr="")

    def get(self, *args):
        if args[:2] == ("ls", "--label"):   # hc ls --label k=v: the terminals with that label
            k, _, v = args[2].partition("=")
            return {"terminals": [t for t in self.terms.values() if (t.get("labels") or {}).get(k) == v]}
        if args[:1] != ("get",):
            return None
        return next((t for a, t in self.terms.items() if args[1] in (a, t.get("name"))), None)


class ReviewedStartsAndRecords(unittest.TestCase):
    """`reviewed` on a task whose brief taught it: Herdr starts the reviewer on HEAD and records its own answer, on that
    commit; the worker's --report is a note, never the round; ready refuses a must-fix verdict on its final commit."""

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "test"))
        from task_kit import Store
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        main, self.wt = os.path.join(self.root, "repo"), os.path.join(self.root, "wt")
        self.git(self.root, "init", "-q", "-b", "main", main)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(main, "config", k, v)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "base")
        self.git(main, "worktree", "add", "-q", "-b", "task/1", self.wt)
        os.makedirs(os.path.join(self.root, "tmp"))
        self.store = Store([{"id": 1, "title": "Fix the login", "prompt": "Make it say fixed.", "state": "running",
                             "mode": "worktree", "worktree": self.wt, "branch": "task/1", "base": "main",
                             "start": self.git(self.wt, "rev-parse", "HEAD"), "agents": [], "review_gate": True,
                             "review_records": True, "tmp": os.path.join(self.root, "tmp")}])
        self.store.loc["folder"] = main
        self.task = self.store.data["tasks"][0]
        self.hc = FakeHc()
        self.said = []
        rv = {"agent": "codex", "command": 'env "PATH=/usr/local/bin:$PATH" codex --no-daemon -c \'x={":root"="read"}\' -m m'}
        patches = [(review_records, "run", self.hc.run), (review_records, "hc_json", self.hc.get),
                   (review_records, "reviewer_row", lambda s, t: rv), (review_records, "must_words", lambda s, t: "major and up"),
                   (commands, "review_limits", lambda *a: (True, self.rounds)), (commands, "view", lambda s, t, live=None, helpers=(): {}),
                   (commands, "carried_over", lambda *a: False)]
        self.rounds = 2
        for obj, name, value in patches:
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name, value in (("open_store", lambda args, write=True, wait=None: self.store),):
            p = mock.patch.object(commands, "open_store", value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(commands, "say", lambda args, v, text=None: self.said.append((v, text)))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"})
        p.start()
        self.addCleanup(p.stop)
        # dmalis/shepherdr#1149: later rounds continue their reviewer by default; these tests read the fresh reviewer's
        # prompt, so they keep it off (test_review_continue.py has the switch on, and reads what a continued round is told)
        self.no_continue = os.path.join(self.root, "settings-fresh.json")
        with open(self.no_continue, "w") as f:
            json.dump({"everywhere": {"tasks": {"review_continue": False}}}, f)
        p = mock.patch.object(settings_mod, "SETTINGS", self.no_continue)
        p.start()
        self.addCleanup(p.stop)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, words):
        with open(os.path.join(self.wt, "login.txt"), "a") as f:
            f.write(words + "\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", words)
        return self.git(self.wt, "rev-parse", "HEAD")

    def reviewed(self, report=None, **more):
        args = argparse.Namespace(id="SHEP-1", json=False, folder=None, report=report, commit=None, proof=None, **more)
        if more.get("go_ahead") is None:
            self.assertTrue(review_records.cmd_reviewed(args))
        else:   # SD-576: a go-ahead is only ever the person's own command, from their own shell
            from shepherdr_task import vision_hold
            with mock.patch.object(vision_hold, "by_person", lambda args=None: True):
                self.assertTrue(review_records.cmd_reviewed(args))
        return self.said[-1]

    def answer(self, row, words, cwd=None, end="complete"):
        """Its reviewer's turn ended: its own log (a Codex rollout, found by its launch id) and hc's turn 1."""
        day = datetime.date.today()
        self.addCleanup(shutil.rmtree, os.path.join(HOME, ".codex"), True)
        with open(row["prompt"]) as f:
            prompt = f.read()
        write(os.path.join(HOME, ".codex", "sessions", f"{day:%Y}", f"{day:%m}", f"{day:%d}",
                           f"rollout-x-{row['id'][3:]}-0000-0000-0000-000000000000.jsonl".replace(row["id"][3:], "33333333")
                           .replace("rollout-x-", f"rollout-{row['id']}-")), codex_rows(prompt, words, end, cwd=cwd or self.wt))
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle"})

    def test_it_starts_the_reviewer_on_head_as_the_workers_child(self):
        a = self.commit("fixed")
        v, text = self.reviewed()
        self.assertIn(f"started your reviewer shep-1-review on commit {a[:7]}", text)
        [row] = self.task["review_launches"]
        [hc] = [c for c in self.hc.calls if c[:2] == ["hc", "run"]]
        self.assertEqual(hc[hc.index("--name") + 1], "shep-1-review")
        for x in ("--cwd", self.wt, "--parent", "t1", "shepherdr.role=reviewer", "shepherdr.agent=codex", f"shepherdr.review={row['id']}",
                  "shepherdr.task=f#1"):
            self.assertIn(x, hc)
        # the brief's command as the worker's shell expands it, then the prompt Herdr wrote, as one word
        argv = hc[hc.index("--") + 1:]
        self.assertEqual(argv[:6], ["env", f"PATH=/usr/local/bin:{os.environ['PATH']}", "codex", "--no-daemon", "-c", 'x={":root"="read"}'])
        self.assertTrue(argv[-1].startswith(f'Review {row["id"]} of "Fix the login" at commit {a}.'), argv[-1])
        for w in ("Make it say fixed.", "Must fix: major and up", f"git -C {self.wt} archive {a}", "the word Verdict and a colon"):
            self.assertIn(w, argv[-1])
        self.assertNotIn("Verdict: must fix", argv[-1], "the prompt never holds a verdict line of its own")
        with open(row["prompt"]) as f:
            self.assertEqual(f.read(), argv[-1], "#255: the prompt is kept beside the launch")
        self.assertEqual(self.task.get("reviews"), None, "no round until its reviewer answered")

    def test_the_waiting_words_say_what_its_first_turn_does(self):
        # layer 6 (#830): "hasn't finished its first answer" never said whether it was at work or stuck before it
        self.commit("fixed")
        self.reviewed()
        k = self.hc.terms[self.task["review_launches"][-1]["address"]]
        k["status_ms"] = int(datetime.datetime(2026, 12, 3, 14, 2).timestamp() * 1000)
        v, text = self.reviewed()
        self.assertIn("is working since 14:02 (first turn)", text)
        k["labels"]["shepherdr.agent"] = "claude"   # Claude Code reports its trust screen; Codex's shows only on screen
        k["status"] = {"state": "blocked", "kind": "permission", "msg": "trust this folder"}
        v, text = self.reviewed()
        self.assertIn("is on its start screen since 14:02: Asks to trust this folder", text)
        self.assertIn("never press keys in it yourself", text)

    def test_a_reviewer_blocked_before_its_first_turn_is_no_round(self):
        self.commit("fixed")
        self.reviewed()
        v, text = self.reviewed()
        self.assertIn("hasn't finished its first answer yet", text)
        self.assertIn("never press keys in it yourself", text)
        self.assertEqual(self.task.get("reviews"), None)
        self.assertEqual(self.task["review_launches"][-1]["state"], "running")
        # it ended there (the person said No, or it froze and was ended): still no round, and the next one starts again
        row = self.task["review_launches"][-1]
        self.hc.terms[row["address"]]["state"] = "finished"
        v, text = self.reviewed()
        self.assertIn("ended without its findings", text)
        self.assertEqual((row["state"], self.task.get("reviews")), ("failed", None))
        v, text = self.reviewed()
        self.assertIn("started your reviewer", text)

    def test_a_contradicted_verdict_records_the_reviewers_words(self):
        a = self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        self.answer(row, "Must fix:\n1. major: the login still says broken on retry.\nFollow-up: none.\nVerdict: must fix")
        v, text = self.reviewed(report="No findings")
        [rec] = self.task["reviews"]
        self.assertEqual((rec["head"], rec["verdict"], rec["launch"], rec["note"]), (a, "must_fix", row["id"], "No findings"))
        self.assertIn("the login still says broken on retry", rec["text"])
        self.assertNotIn("No findings", rec["text"])
        self.assertIn("Its verdict: must fix", text)
        self.assertEqual(self.hc.terms[row["address"]]["state"], "finished", "ended once its answer is recorded")
        self.task["head"] = a
        why = review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False)
        self.assertIn(f"Your reviewer found what must be fixed on {a[:7]}", why)
        # all rounds used: still refused on that commit (the fix is a new commit)
        self.rounds = 1
        self.assertIn("must be fixed", review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False))
        # its record is never started again on the same commit, unless its worker disputes it with its reasons
        self.rounds = 2
        v, text = self.reviewed()
        self.assertIn("already reviewed commit", text)

    def test_a_reviewer_that_could_not_run_uses_no_round(self):
        """dmalis/shepherdr#1069: a Codex reviewer inside the wall read nothing and said "review incomplete" as a must-fix,
        which used the task's one round. Asked to, it says couldn't run instead: no round, its reason shown, and the
        next reviewed starts it again."""
        self.rounds = 1
        self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        with open(row["prompt"]) as f:
            self.assertIn("your verdict is couldn't run, then a dash and what failed", f.read())
        self.answer(row, "No findings: every command failed.\nVerdict: couldn't run - bwrap: no permissions to create a "
                         "new namespace")
        v, text = self.reviewed()
        self.assertEqual(self.task.get("reviews"), None)
        self.assertEqual((row["state"], row["why"]), ("failed", "couldn't run"))
        self.assertIn("it couldn't run here", text)
        self.assertIn("bwrap: no permissions to create a new namespace", text)
        self.assertIn("It is no review round", text)
        self.assertNotIn("must fix", text)
        v, text = self.reviewed()
        self.assertIn("started your reviewer", text)

    def test_a_must_fix_in_the_last_round_names_the_next_step(self):
        # Feedback e5066f7a42: the one round said must fix and reviewed's output stopped at the verdict, so its worker
        # couldn't tell that ready now takes the fix unreviewed
        self.rounds = 1
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "1. major: retry breaks.\nVerdict: must fix")
        v, text = self.reviewed()
        self.assertIn("Its verdict: must fix", text)
        self.assertIn(f"No review rounds are left (1 of 1 used): fix what must be fixed on {a[:7]}, commit, and say ready, "
                      "writing in --details that the last fix wasn't reviewed again. Don't run reviewed again.", text)
        self.assertNotIn("When you start the next round", text, "there is no next round")
        # with a round left, the next round is the step, as before
        self.rounds = 2
        self.task["reviews"].clear()
        self.task["review_launches"].clear()
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "1. major: retry breaks.\nVerdict: must fix")
        v, text = self.reviewed()
        self.assertNotIn("No review rounds are left", text)
        self.assertIn("When you start the next round", text)

    def test_a_disputed_must_fix_is_reviewed_again_with_the_workers_reasons(self):
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "1. major: retry breaks.\nVerdict: must fix")
        self.reviewed()
        v, text = self.reviewed(report="Retry is covered by test_retry; the finding reads an old file.")
        self.assertIn(f"on commit {a[:7]} (round 2 of 2", text)
        prompt = self.hc.calls[-1][-1]
        self.assertNotIn("The last recorded round", prompt, "the same commit: its whole change again, not an empty diff")
        self.assertIn(f"Round 1, on commit {a[:12]}, verdict: must fix. Its findings (its reviewer's own words):\n1. major: "
                      "retry breaks.\nVerdict: must fix\n\nThe newest round above, on this same commit, found what must be "
                      "fixed, and your worker disputes it below: judge each finding again, on the code.\n\nYour worker's own "
                      "words on those findings (its reasons, not a reviewer's):\nRetry is covered by test_retry", prompt)

    def test_a_stale_verdict_stays_on_the_commit_it_reviewed(self):
        a = self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        b = self.commit("a fix made while it reviewed")
        self.answer(row, "Nothing at or above major.\nVerdict: nothing to fix")
        v, text = self.reviewed()
        [rec] = self.task["reviews"]
        self.assertEqual(rec["head"], a, "on the commit it was started on, never the HEAD it was recorded at")
        self.assertIn(f"Your branch has a commit newer than it: {b[:7]} (HEAD)", text)

    def test_a_new_head_after_review_needs_its_own_round(self):
        a = self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        self.answer(row, "Verdict: must fix")
        self.reviewed()
        b = self.commit("the fix")
        self.task["head"] = b
        why = review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False)
        self.assertIn(f"your final commit {b[:7]} isn't reviewed. Run", why)
        self.assertIn("Herdr starts your reviewer on it", why)
        v, text = self.reviewed()
        self.assertIn(f"on commit {b[:7]} (round 2 of 2", text)
        prompt = self.hc.calls[-1][-1]
        self.assertIn(f"The last recorded round, round 1, was on {a[:12]}: review only the task's own change since, "
                      f"`git -C {self.wt} diff {a}..{b}`", prompt)
        self.assertIn(f"newest first (rebased copies of ones it read left out):\n{b[:12]} the fix\n", prompt)
        self.assertIn(f"Round 1, on commit {a[:12]}, verdict: must fix. Its findings (its reviewer's own words):\nVerdict: "
                      "must fix", prompt)
        self.answer(self.task["review_launches"][-1], "Fixed.\nVerdict: nothing to fix")
        self.reviewed()
        self.assertIsNone(review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False))

    def test_its_launch_is_kept_for_after_a_compaction(self):
        self.commit("fixed")
        self.reviewed()
        [line] = review_records.show_lines(self.task)
        row = self.task["review_launches"][-1]
        self.assertIn(f"reviewer launch {row['id']} (running): shep-1-review on commit", line)
        self.assertIn("codex --no-daemon", line)
        self.assertIn(row["prompt"], line)
        # the same `reviewed` again says where it is, and never starts a second one
        self.reviewed()
        self.assertEqual(len(self.task["review_launches"]), 1)
        self.assertEqual([c for c in self.hc.calls if c[:2] == ["hc", "run"]].__len__(), 1)

    def test_a_reviewer_it_did_not_start_is_never_a_second_one(self):
        self.commit("fixed")
        self.hc.terms["t5"] = {"address": "t5", "name": "shep-1-review", "state": "live", "turn": 0}
        with self.assertRaises(Exception) as e:
            self.reviewed()
        self.assertIn("still running", str(e.exception))

    def test_uncommitted_changes_are_refused_before_a_start(self):
        self.commit("fixed")
        with open(os.path.join(self.wt, "login.txt"), "a") as f:
            f.write("more\n")
        with self.assertRaises(Exception):
            self.reviewed()
        self.assertNotIn("review_launches", self.task)

    def test_the_brief_names_one_command_that_gives_the_launch_back(self):
        """#255, feedback a89512f623: a summarized worker got only a placeholder of its reviewer's command back. Either
        brief names the one documented command that gives it back exactly."""
        with mock.patch.object(review_records, "setting_on", lambda s, t: True):
            words = review_records.brief_words(self.store, self.task, "ht", "/f")
        self.assertIn("Lost track (after a compaction)? Run `ht reviewed SHEP-1 --folder /f` again", words)
        self.assertIn("`ht show SHEP-1 --folder /f` prints its exact launch command", words)
        with mock.patch.object(review_records, "setting_on", lambda s, t: False):
            self.assertEqual(review_records.brief_words(self.store, self.task, "ht", "/f"), "")
        self.assertNotIn("review_records", self.task, "the setting off: unstamped, the old way")
        self.assertIn("`ht show SHEP-1 --folder /f` prints it exactly, on its Settings line Reviewer",
                      review_records.lost_words(self.store, self.task, "ht", "/f"))

    def test_several_reviewers_are_each_fixed_with_the_brief(self):
        """dmalis/shepherdr#730: 3.2.26's Review by both is started and recorded by Herdr too, one slot per reviewer,
        fixed with the brief; a reviewer whose CLI can't review here is kept as missing, never dropped. One reviewer:
        nothing kept, as before."""
        from shepherdr_task import settings
        lines = [{"label": "Reviewer", "value": {"agent": "codex", "command": "codex -m a"},
                  "notice": "Claude Code can't review because it isn't installed here."}]
        with mock.patch.object(review_records, "setting_on", lambda s, t: True), \
                mock.patch.object(settings, "reviewer_picks", lambda s, t, space=None: [{"agent": "codex"}, {"agent": "claude"}]), \
                mock.patch.object(settings, "task_settings", lambda s, t, space=None: lines):
            words = review_records.brief_words(self.store, self.task, "ht", "/f")
        self.assertTrue(review_records.on(self.task))
        self.assertEqual(self.task["review_reviewers"], [
            {"agent": "codex", "command": "codex -m a", "model": "default"},
            {"agent": "claude", "why": "Claude Code can't review because it isn't installed here."}])
        self.assertIn("You have 2 reviewers (Codex and Claude Code, one per Reviewer line): Herdr starts them side by side", words)
        self.assertIn("A round passes only when every one passes", words)
        with mock.patch.object(review_records, "setting_on", lambda s, t: True), \
                mock.patch.object(settings, "reviewer_picks", lambda s, t, space=None: [{"agent": "codex"}]):
            words = review_records.brief_words(self.store, self.task, "ht", "/f")
        self.assertNotIn("review_reviewers", self.task, "one reviewer: review_records' own way, unchanged")
        self.assertNotIn("You have", words)

    def test_the_brief_asks_for_the_proof_before_the_round_while_proof_is_on(self):
        """dmalis/shepherdr#678: the proof is published before `reviewed`, so the reviewer's packet lists it; with Proof
        off the step is as before."""
        from shepherdr_task import review_proof
        with mock.patch.object(review_records, "setting_on", lambda s, t: True), \
                mock.patch.object(review_proof, "asked", lambda s, t: True):
            words = review_records.brief_words(self.store, self.task, "ht", "/f")
        proof = words.index("publish your proof page (Proof is on: `shepherdr-artifact publish")
        self.assertLess(words.index("Commit, run your checks that need a unix socket"), proof)
        self.assertLess(proof, words.index("then run `ht reviewed SHEP-1 --folder /f`"), "the proof first, then the round")
        with mock.patch.object(review_records, "setting_on", lambda s, t: True), \
                mock.patch.object(review_proof, "asked", lambda s, t: False):
            words = review_records.brief_words(self.store, self.task, "ht", "/f")
        self.assertIn("Commit, run your checks that need a unix socket, then run `ht reviewed SHEP-1 --folder /f`", words)
        self.assertNotIn("proof page", words)

    # ---- review round 1's findings (each failed before its fix) ----------------------------------------------------

    def refused(self):
        return review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False)

    def test_a_long_answer_keeps_its_verdict(self):
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "1. major: x.\n" + "detail " * 3000 + "\nVerdict: must fix")
        self.reviewed()
        [rec] = self.task["reviews"]
        self.assertEqual(rec["verdict"], "must_fix")
        self.assertLessEqual(len(rec["text"]), review_log.TEXT_MAX + 100)
        self.assertTrue(rec["text"].endswith("Verdict: must fix"), "its end, where the verdict is, is kept")
        self.task["head"] = a
        self.assertIn("must be fixed", self.refused())

    def test_herdrs_own_restack_keeps_a_must_fix_verdict(self):
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "Verdict: must fix")
        self.reviewed()
        self.task["moved_heads"] = [{"from": a, "to": "f" * 40}]
        self.task["head"] = "f" * 40
        self.assertIn(f"must be fixed on {a[:7]}", self.refused())

    def test_a_reviewer_on_a_later_turn_is_never_interrupted(self):
        self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        self.answer(row, "Verdict: nothing to fix")
        self.hc.terms[row["address"]].update(turn=1, status={"state": "working"})   # the person asked it something
        v, text = self.reviewed()
        self.assertEqual(len(self.task["reviews"]), 1, "its first answer is the round")
        self.assertEqual(self.hc.terms[row["address"]]["state"], "live")
        self.assertNotIn(["hc", "kill", row["address"]], self.hc.calls)
        self.assertIn("left running", text)

    def test_no_base_is_refused_never_a_diff_of_the_working_files(self):
        self.commit("fixed")
        self.task["base"] = "trunk"
        with self.assertRaises(Exception) as e:
            self.reviewed()
        self.assertIn("can't find trunk", str(e.exception))
        self.assertNotIn("review_launches", self.task)

    def test_another_runs_foreground_log_never_hides_its_own(self):
        self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        self.answer(row, "Verdict: must fix")
        other = write(os.path.join(self.root, "other.jsonl"), codex_rows("Review rv-ffffffffffff of x.", "Verdict: nothing to fix"))
        self.hc.terms[row["address"]]["foreground"] = {"pid": 4242}
        with mock.patch.object(sessions, "session_of", lambda pid: (None, other)):
            self.reviewed()
        self.assertEqual(self.task["reviews"][-1]["verdict"], "must_fix")

    def test_an_idle_reviewer_whose_log_never_finishes_fails_in_bounded_time(self):
        self.commit("fixed")
        self.reviewed()
        row = self.task["review_launches"][-1]
        self.answer(row, "half an answer", end=None)   # its turn ended on hc, its log has no finished answer
        v, text = self.reviewed()
        self.assertIn("its log has no finished answer yet", text)
        row["quiet_since"] -= review_records.LOST_MS
        v, text = self.reviewed()
        self.assertIn("ended without its findings", text)
        self.assertEqual((row["state"], self.task.get("reviews")), ("failed", None))

    def test_review_off_lets_ready_take_a_must_fix_commit(self):
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "Verdict: must fix")
        self.reviewed()
        self.task["head"] = a
        with mock.patch.object(commands, "review_limits", lambda *x: (False, 2)):
            self.assertIsNone(self.refused())

    def test_a_retry_keeps_the_briefs_reviewer_cli(self):
        self.task["review_reviewer"] = {"agent": "codex", "command": "codex --no-daemon -m m"}
        with mock.patch.object(review_records, "reviewer_row", lambda s, t: {"agent": "claude", "command": "claude -p"}):
            self.commit("fixed")
            self.reviewed()
        [hc] = [c for c in self.hc.calls if c[:2] == ["hc", "run"]]
        self.assertIn("shepherdr.agent=codex", hc)
        self.assertEqual(hc[hc.index("--") + 1:-1], ["codex", "--no-daemon", "-m", "m"])

    def test_a_kill_that_times_out_never_loses_the_round(self):
        self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], "Verdict: nothing to fix")
        real = self.hc.run

        def slow(argv, **kw):
            if argv[:2] == ["hc", "kill"]:
                raise subprocess.TimeoutExpired(argv, 30)
            return real(argv, **kw)
        with mock.patch.object(review_records, "run", slow):
            v, text = self.reviewed()
        self.assertEqual(self.task["reviews"][-1]["verdict"], "clear")
        self.assertIn("left running", text)

    def test_a_start_hc_never_confirmed_waits_for_the_person_and_never_starts_again(self):
        """dmalis/shepherdr#741: one reviewer's `hc run` timed out (it may have begun, and its provider refused it). It
        was nothing saved, so the next reviewed started a second one in silence. Now it is kept, "didn't confirm its
        start", the person's as on the multi-reviewer path: started again only on their --go-ahead."""
        a = self.commit("fixed")
        real = self.hc.run

        def slow(argv, **kw):
            got = real(argv, **kw)
            if argv[:3] == ["hc", "run", "--bg"]:
                raise subprocess.TimeoutExpired(argv, 30)
            return got
        starts = lambda: len([c for c in self.hc.calls if c[:3] == ["hc", "run", "--bg"]])  # noqa: E731
        with mock.patch.object(review_records, "run", slow):
            v, text = self.reviewed()
        [row] = self.task["review_launches"]
        self.assertEqual((row["state"], row["why"], row["sha"], row["name"]), ("failed", "unconfirmed", a, "shep-1-review"))
        self.assertIn("didn't confirm its start", text)
        self.assertIn('--go-ahead "<their own words>"', text, "the person's two choices, as for a refused reviewer")
        self.assertIn("question tool", text)
        from shepherdr_task.base import Fail
        for _ in range(2):
            with self.assertRaises(Fail) as e:
                self.reviewed()
            self.assertIn("didn't confirm its start", str(e.exception))
        self.assertEqual(starts(), 1, "never started again on its own")
        # it had begun: the person's go-ahead once it ended starts it again
        addr = next(x for x, k in self.hc.terms.items() if k["name"] == "shep-1-review")
        self.hc.terms[addr]["state"] = "finished"
        v, text = self.reviewed(go_ahead="Start it again")
        self.assertIn("started your reviewer", text)
        self.assertEqual(starts(), 2)

    def test_a_research_task_keeps_its_artifact_round_when_it_names_one(self):
        """--proof names the artifact its own reviewer read: that round keeps its own path (#423)"""
        self.assertFalse(review_records.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=False, folder=None,
                                                                        report="x", commit=None, proof="p1")))

    def test_a_task_with_no_commit_has_nothing_to_review(self):
        """Layer 8 (#832; Feedback 26c5d9b252, d97d03d2c9): reviewed on a task with no commit of its own never records a
        round no reviewer ran: one line says Review skips it and ready closes it"""
        from shepherdr_task.base import Fail
        before = list(self.task.get("reviews") or [])
        with self.assertRaises(Fail) as e:
            self.reviewed()
        said = str(e.exception)
        self.assertIn("has no commit of its own, so there is nothing to review", said)
        self.assertIn("ready", said)
        self.assertEqual(self.task.get("reviews") or [], before, "no round recorded")
        self.assertEqual([c for c in self.hc.calls if c[:3] == ["hc", "run", "--bg"]], [], "no reviewer started")
        self.assertIn("If its work is an artifact, publish it", said)

    def test_a_research_task_is_reviewed_on_its_artifact_at_one_version(self):
        """Checks preflight before start (#1122): a research task in a worktree with Herdr starting reviewers asked
        twice how to review its work, then handed in without a round. reviewed now names its artifact, pinned by
        version, and the one command that records its round there; that command records it on that version."""
        from shepherdr_task import proof
        arts = [{"id": "map-1", "title": "Migration map", "version": 3, "task": "SHEP-1", "at": 5, "files": ["index.html"]}]
        with mock.patch.object(proof, "artifacts_of", lambda folder: arts), \
                mock.patch.object(proof, "artifact_anywhere", lambda ref: None):
            with self.assertRaises(Fail) as e:
                self.reviewed()
            said = str(e.exception)
            for w in ("its artifact Migration map (map-1, v3)", "Start your reviewer yourself",
                      "reviewed SHEP-1", "--proof map-1 --report", "Nothing was recorded now"):
                self.assertIn(w, said)
            self.assertEqual(self.task.get("reviews") or [], [], "nothing recorded on its say-so")
            self.assertEqual([c for c in self.hc.calls if c[:3] == ["hc", "run", "--bg"]], [], "Herdr starts none")
            # what it names records the round on that version, never on a commit
            self.assertFalse(review_records.cmd_reviewed(argparse.Namespace(
                id="SHEP-1", json=False, folder=None, report="clean", commit=None, proof="map-1")))
            commands.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=False, folder=None, report="clean", commit=None,
                                                     proof="map-1"))
        [r] = self.task["reviews"]
        self.assertEqual((r.get("head"), r["artifact"]), (None, {"id": "map-1", "title": "Migration map", "version": 3}))

    def test_show_prints_the_whole_launch(self):
        self.commit("fixed")
        self.reviewed()
        [line] = review_records.show_lines(self.task)
        for w in ("--parent t1", "shepherdr.task=f#1", "shepherdr.agent=codex", "--cwd"):
            self.assertIn(w, line)

    def test_a_task_its_brief_did_not_teach_records_as_before(self):
        self.task.pop("review_records")
        self.assertFalse(review_records.cmd_reviewed(argparse.Namespace(id="SHEP-1", json=False, folder=None, report="x",
                                                                        commit=None, proof=None)))


class IssuesRestartsRefusalsAndDesign(unittest.TestCase):
    """dmalis/shepherdr#543, #544, #548 and feedback c9ffcc8272, on ReviewedStartsAndRecords' task and fakes (its setUp,
    reused, so its own tests don't run twice)."""

    setUp = ReviewedStartsAndRecords.setUp
    git, commit, reviewed, answer, refused = (ReviewedStartsAndRecords.git, ReviewedStartsAndRecords.commit,
                                             ReviewedStartsAndRecords.reviewed, ReviewedStartsAndRecords.answer,
                                             ReviewedStartsAndRecords.refused)

    def launch(self):
        return self.task["review_launches"][-1]

    def start_args(self):
        [*_, hc] = [c for c in self.hc.calls if c[:2] == ["hc", "run"]]
        return hc

    # ---- #543: what its sandbox can't fetch ------------------------------------------------------------------------

    def gh(self, issues):
        """gh issue view as GitHub answers it, for these issue numbers; every call kept."""
        calls = []

        def run(argv, **kw):
            calls.append(list(argv))
            n = int(argv[argv.index("view") + 1])
            if n not in issues:
                return types.SimpleNamespace(returncode=1, stdout="", stderr="GraphQL: Could not resolve to an issue")
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(issues[n]), stderr="")
        from shepherdr_task import ghbudget, review_issues, store
        for obj, name, value in ((review_issues, "run", run), (ghbudget, "held", lambda args: None),
                                 (store, "remote_repo", lambda folder: "o/r")):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        return calls

    def test_the_reviewer_gets_the_issues_and_the_planned_description(self):
        self.task["prompt"] = "Fix the login (#12). Its spec: `see #99 in code`."
        calls = self.gh({7: {"number": 7, "title": "Login says broken", "state": "OPEN", "url": "https://x/7",
                             "body": "Retry must say fixed too.",
                             "comments": [{"author": {"login": "pat"}, "createdAt": "2026-11-28T10:00:00Z",
                                           "body": "And the error page."}]},
                         12: {"number": 12, "title": "Old login bug", "state": "CLOSED", "body": "", "comments": []}})
        self.commit("fixed")
        v, text = self.reviewed(pr_body="Says fixed on retry.\n\nPart of #7")
        row = self.launch()
        path = os.path.join(self.task["tmp"], f"review-{row['id']}-issues.md")
        with open(path) as f:
            got = f.read()
        for w in ("## The planned pull request description", "Your worker's own (--pr-body).", "Says fixed on retry.",
                  "## #7 (Part of): Login says broken", "State: open · https://x/7", "Retry must say fixed too.",
                  "pat, 2026-11-28:\nAnd the error page.", "## #12 (named in the brief): Old login bug", "(no body)"):
            self.assertIn(w, got)
        self.assertNotIn("#99", got, "a number in code is no issue")
        self.assertEqual([c[c.index("view") + 1] for c in calls], ["7", "12"], "Part of first")
        self.assertTrue(all(c[1:3] == ["issue", "view"] and "--repo" in c for c in calls), "gh issue view only")
        with open(row["prompt"]) as f:
            prompt = f.read()
        self.assertIn(f"read for you when this round started: {path} (the planned pull request description and the issues "
                      "the task names: #7, #12)", prompt)
        self.assertEqual(self.task["pr_body"], "Says fixed on retry.\n\nPart of #7", "kept for ready")

    def test_pr_body_with_proof_is_refused_for_what_is_wrong(self):
        # Feedback 2105acf62d: reviewed --proof <id> --pr-body said "--pr-body is only for a task whose brief says Herdr
        # starts its reviewer" on a task whose reviewer Herdr starts; a plain reviewed then started it
        self.commit("fixed")
        args = argparse.Namespace(id="SHEP-1", json=False, folder=None, report=None, commit=None, proof="a1b2c3",
                                  pr_body="Says fixed.\n\nPart of #7", pr_body_file=None, design=None, go_ahead=None,
                                  without=None, answer=None)
        with mock.patch.object(commands, "own_core_check", lambda: None), self.assertRaises(Fail) as e:
            commands.cmd_reviewed(args)
        said = str(e.exception)
        self.assertNotIn("--pr-body is only for", said)
        self.assertIn("Leave out --proof", said)
        self.assertNotIn("review_launches", self.task, "nothing started")
        # the same without --proof: taken, and its reviewer starts
        args.proof = None
        with mock.patch.object(commands, "own_core_check", lambda: None):
            commands.cmd_reviewed(args)
        self.assertIn("started your reviewer", self.said[-1][1])
        self.assertEqual(self.task["pr_body"], "Says fixed.\n\nPart of #7")
        # a task whose rounds its worker records itself: still refused, naming that rule
        self.task["review_records"] = False
        args.pr_body = "Again."
        with mock.patch.object(commands, "own_core_check", lambda: None), self.assertRaises(Fail) as e:
            commands.cmd_reviewed(args)
        self.assertIn("--pr-body is only for a task whose brief says Herdr starts its reviewer", str(e.exception))

    def test_an_issue_github_cant_give_says_so_and_the_round_still_starts(self):
        self.task["prompt"] = "Part of #5"
        self.gh({})
        self.commit("fixed")
        v, text = self.reviewed()
        self.assertIn("started your reviewer", text)
        with open(os.path.join(self.task["tmp"], f"review-{self.launch()['id']}-issues.md")) as f:
            got = f.read()
        self.assertIn("## #5 (Part of)\n\nHerdr couldn't read it: GraphQL: Could not resolve to an issue.", got)
        self.assertIn("There is none yet: ready writes it", got)

    def test_every_issue_keeps_its_share_of_the_file(self):
        """Review round 1: a long description and two issues at their limits cut the third one out whole."""
        from shepherdr_task import review_issues
        long = {"title": "Long", "state": "OPEN", "body": "b" * review_issues.BODY_MAX,
                "comments": [{"author": {"login": "p"}, "body": "c" * review_issues.COMMENT_MAX}] * review_issues.COMMENTS}
        self.task["prompt"] = "Part of #1\nPart of #2\nPart of #3"
        self.gh({1: dict(long, number=1), 2: dict(long, number=2), 3: dict(long, number=3, title="The third")})
        self.task["pr_body"] = "d" * review_issues.DESCRIPTION_MAX
        path, words = review_issues.write(self.store, self.task, self.wt, "rv-x")
        with open(path) as f:
            got = f.read()
        self.assertLessEqual(len(got), review_issues.TOTAL_MAX)
        self.assertIn("## #3 (Part of): The third", got)
        # final check: six at their limits kept every heading but cut every comment, and went past the cap
        self.task["prompt"] = "\n".join(f"Part of #{n}" for n in range(1, 7))
        self.gh({n: dict(long, number=n, title=f"Issue {n}") for n in range(1, 7)})
        path, words = review_issues.write(self.store, self.task, self.wt, "rv-y")
        with open(path) as f:
            got = f.read()
        self.assertLessEqual(len(got), review_issues.TOTAL_MAX)
        for n in range(1, 7):
            part = got.split(f"## #{n} (Part of): Issue {n}")[1].split("\n## #")[0]
            self.assertIn("### Comments (10)", part)
            self.assertIn("\np, :\ncc", part, "its comments get room too")

    def test_no_temp_folder_is_no_file_and_no_words(self):
        from shepherdr_task import review_issues
        self.task["tmp"] = os.path.join(self.root, "gone")
        self.assertEqual(review_issues.write(self.store, self.task, self.wt, "rv-x"), (None, None))

    # ---- #544: a restart keeps its reviewer's round ----------------------------------------------------------------

    def test_its_reviewer_outlives_its_worker(self):
        self.commit("fixed")
        self.reviewed()
        hc = self.start_args()
        self.assertEqual(hc[hc.index("--parent"):hc.index("--parent") + 3], ["--parent", "t1", "--outlive-parent"])

    def test_a_new_worker_is_told_of_its_live_reviewer_and_records_its_round(self):
        a = self.commit("fixed")
        self.reviewed()
        row = self.launch()
        said = review_records.still_running_words(self.store, self.task)
        self.assertIn(f"Your reviewer shep-1-review is still at work on review round 1 (commit {a[:7]})", said)
        self.assertIn("Don't start another: wait for it with", said)
        self.assertIn("wait-for shep-1-review --timeout 540", said)
        # the new worker (another terminal) records it: the same launch, round 1
        self.answer(row, "Verdict: nothing to fix")
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t2"}):
            v, text = self.reviewed()
        self.assertIn("review round 1 of 2 recorded", text)
        self.assertEqual([r["launch"] for r in self.task["reviews"]], [row["id"]])

    def test_a_reviewer_that_answered_before_the_restart_is_recorded(self):
        self.commit("fixed")
        self.reviewed()
        row = self.launch()
        self.answer(row, "Verdict: must fix")
        self.hc.terms[row["address"]]["state"] = "finished"
        said = review_records.still_running_words(self.store, self.task)
        self.assertIn("gave its answer on review round 1", said)
        v, text = self.reviewed()
        self.assertIn("review round 1 of 2 recorded", text)

    def test_one_that_ended_with_its_old_worker_starts_again_on_the_same_round(self):
        a = self.commit("fixed")
        self.reviewed()
        row = self.launch()
        self.hc.terms[row["address"]]["state"] = "finished"   # killed with its parent, before --outlive-parent
        said = review_records.still_running_words(self.store, self.task)
        self.assertIn("ended with the agent you replace, before its findings: no round used", said)
        self.assertEqual((row["state"], row["why"]), ("failed", "restarted"))
        v, text = self.reviewed()
        self.assertIn(f"on commit {a[:7]} (round 1 of 2", text, "the same round, none counted")
        self.assertEqual(commands.rounds_used(self.task), 0)

    def test_a_refusal_stays_one_across_a_restart(self):
        """Review round 1: a finished reviewer whose log said an error was marked "restarted", and a plain reviewed
        started another; one whose terminal said error before any log became "no log", never refused."""
        from shepherdr_task.base import Fail
        self.commit("fixed")
        self.reviewed()
        row = self.launch()
        self.answer(row, None, end="error")
        self.hc.terms[row["address"]]["state"] = "finished"
        said = review_records.still_running_words(self.store, self.task)
        self.assertIn("ended in an error before its findings, which can be its provider refusing it", said)
        self.assertIn("--without", said)
        self.assertEqual((row["state"], row["why"], row["refused"]), ("failed", "an error", True))
        with self.assertRaises(Fail):
            self.reviewed()
        self.assertEqual(len([c for c in self.hc.calls if c[:2] == ["hc", "run"]]), 1, "never started again")

    def test_an_error_hc_saw_before_any_log_is_a_refusal(self):
        self.commit("fixed")
        self.reviewed()
        row = self.launch()
        self.hc.terms[row["address"]].update(turn=1, status={"state": "error"})   # no log written
        v, text = self.reviewed()
        self.assertTrue(v.get("refused"))
        self.assertEqual((row["why"], row["refused"]), ("an error", True))
        # across a restart too: its terminal ended, hc's error status kept
        self.task["review_launches"].append(dict(row, id="rv-2", state="running", address="t20"))
        self.hc.terms["t20"] = {"address": "t20", "state": "finished", "turn": 1, "status": {"state": "error"}}
        said = review_records.still_running_words(self.store, self.task)
        self.assertIn("ended in an error", said)
        self.assertEqual(self.task["review_launches"][-1]["why"], "an error")

    def test_an_error_after_a_turn_without_words_is_a_refusal_too(self):
        """Final check: hc said error and its log's turn ended without words: a plain reviewed started a second one."""
        from shepherdr_task.base import Fail
        self.commit("fixed")
        self.reviewed()
        row = self.launch()
        self.answer(row, None, end="aborted")   # its log: a turn cut off, no findings
        self.hc.terms[row["address"]].update(state="finished", status={"state": "error"})
        v, text = self.reviewed()
        self.assertTrue(v.get("refused"))
        self.assertEqual((row["why"], row["refused"]), ("an error", True))
        with self.assertRaises(Fail):
            self.reviewed()
        self.assertEqual(len([c for c in self.hc.calls if c[:2] == ["hc", "run"]]), 1, "never started again")

    def test_no_launch_running_says_nothing(self):
        self.assertEqual(review_records.still_running_words(self.store, self.task), "")

    # ---- #548: a refused reviewer, then the person's hand-in without review ----------------------------------------

    def refuse(self):
        a = self.commit("fixed")
        self.reviewed()
        row = self.launch()
        self.answer(row, None, end="error")
        v, text = self.reviewed()
        return a, row, v, text

    def test_a_refused_reviewer_is_recorded_and_offers_both_choices(self):
        a, row, v, text = self.refuse()
        self.assertTrue(row["refused"])
        self.assertEqual((row["state"], row["why"]), ("failed", "an error"))
        self.assertIn("which can be its provider refusing it", text)
        self.assertIn("--without", text)
        self.assertTrue(v.get("refused"))
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail) as e:
            self.reviewed()
        self.assertIn("doesn't start it again on its own", str(e.exception))

    def test_the_persons_hand_in_without_review_passes_ready_and_says_so(self):
        from shepherdr_task import github, review_without
        from shepherdr_task.base import Fail
        a, row, *_ = self.refuse()
        self.task["head"] = a
        self.assertIn("isn't reviewed", self.refused())
        with self.assertRaises(Fail):
            self.reviewed(without=" ")   # the person's own words, never empty
        v, text = self.reviewed(without="Ready without review")
        self.assertIn("recorded the person's word to hand it in without review (\"Ready without review\")", text)
        self.assertIsNone(self.refused(), "ready takes it")
        note = review_without.note(self.task)
        self.assertEqual(note, "No review ran: its Codex reviewer ended in an error before its findings (which can be its "
                               "provider refusing it), and the person said to hand it in without review: “Ready without "
                               "review”.")
        self.assertEqual(review_without.with_note("- Says fixed", self.task), f"- Says fixed\n- {note}")
        self.assertEqual(review_without.with_note(f"- Says fixed\n- {note}", self.task), f"- Says fixed\n- {note}", "once")
        self.task["pr_body"] = "Says fixed.\n\nPart of #7"
        self.assertIn(note, github.pr_body(self.store, self.task, "Says fixed"))
        # a reviewer's own must-fix on the final commit still refuses it
        self.task["reviews"] = [{"head": a, "verdict": "must_fix", "text": "Verdict: must fix", "at": 1, "launch": "rv-1"}]
        self.assertIn("must be fixed", self.refused())

    def test_an_open_pull_request_gets_the_no_review_line(self):
        """Review round 1: ready's --pr-body edit of an open pull request sent the body without its no-review line, and a
        body already on file got no edit at all."""
        from shepherdr_task import github
        a, *_ = self.refuse()
        self.reviewed(without="Ready without review")
        self.task["pr"] = {"number": 4, "repo": "o/r"}
        self.task["pr_body"], self.task["pr_body_new"] = "My own words.\n\nPart of #7", True
        sent, shown = [], {"body": "My own words.\n\nPart of #7"}

        def gh(*args, cwd=None):
            if args[:2] == ("pr", "view"):
                return True, shown["body"], ""
            if args[:2] == ("pr", "edit"):
                sent.append(args[args.index("--body") + 1])
                shown["body"] = sent[-1]
            return True, "", ""
        with mock.patch.object(github, "gh", gh), mock.patch("shepherdr_task.merge_guard.edited", lambda t: None):
            github.pr_describe(self.store, self.task, "Says fixed")
            self.assertIn("No review ran", sent[-1])
            self.assertTrue(sent[-1].startswith("My own words.\n\nPart of #7"))
            sent.clear()
            shown["body"] = "My own words, edited on GitHub."   # a body on file, no new one given
            github.pr_describe(self.store, self.task, "Says fixed")
            self.assertEqual(len(sent), 1)
            # dmalis/shepherdr#635: its Part of #7 line, gone from GitHub, comes back in that same one edit
            self.assertTrue(sent[0].startswith("Part of #7\n\nMy own words, edited on GitHub.\n\nNo review ran"), sent[0])
            github.pr_describe(self.store, self.task, "Says fixed")
            self.assertEqual(len(sent), 1, "once")
            # final check: an adopted one (its description only on GitHub, a person's) and another branch's it continues
            for pr in ({"number": 4, "repo": "o/r"}, {"number": 4, "repo": "o/r", "branch": "theirs"}):
                self.task.pop("pr_body", None)
                self.task["pr"] = pr
                sent.clear()
                shown["body"] = "A person's words."
                github.pr_describe(self.store, self.task, "Says fixed")
                self.assertEqual(len(sent), 1, pr)
                self.assertTrue(sent[0].startswith("A person's words.\n\nNo review ran"), sent[0])
                github.pr_describe(self.store, self.task, "Says fixed")
                self.assertEqual(len(sent), 1, "once")
            # review round 2: another "No review ran" (an older commit's) is not this hand-in's line
            sent.clear()
            shown["body"] = "A person's words. No review ran on the previous commit."
            github.pr_describe(self.store, self.task, "Says fixed")
            self.assertEqual(len(sent), 1)
            self.assertIn("the person said to hand it in without review", sent[0])
        # and GitHub refusing the read or the edit fails ready (its work pushed), never a silent success
        from shepherdr_task.base import Fail
        shown["body"] = "A person's words."
        for refuse in ("view", "edit"):
            def gh2(*args, cwd=None, refuse=refuse):
                if args[1] == refuse:
                    return False, "", "HTTP 403"
                return gh(*args, cwd=cwd)
            with mock.patch.object(github, "gh", gh2), mock.patch("shepherdr_task.merge_guard.edited", lambda t: None):
                with self.assertRaises(Fail) as e:
                    github.pr_describe(self.store, self.task, "Says fixed")
            self.assertIn("Couldn't add the no-review line to pull request #4", str(e.exception))
        self.task["pr_body"], self.task["pr_body_new"] = "Mine.", True
        with mock.patch.object(github, "gh", lambda *a, cwd=None: (False, "", "HTTP 403")), \
                mock.patch("shepherdr_task.merge_guard.edited", lambda t: None), self.assertRaises(Fail):
            github.pr_describe(self.store, self.task, "Says fixed")
        self.assertTrue(self.task.get("pr_body_new"), "offered again on the next ready")
        # review round 3: never Ready (so never Accepted) while its pull request doesn't say so
        self.task["state"] = "running"
        with mock.patch.object(commands, "github", lambda s: "o/r"), \
                mock.patch.object(commands, "pr_open", mock.Mock(side_effect=github.Unsaid("Couldn't add the no-review line"))), \
                self.assertRaises(github.Unsaid):
            commands.finalize(self.store, self.task)
        self.assertEqual(self.task["state"], "running")
        # review round 4: through pr_open, GitHub failing its state lookup (a limit, an outage) skipped the description
        # and the saved pull request went Ready
        for said in ("API rate limit exceeded", "HTTP 503"):
            self.task["pr"] = {"number": 4, "repo": "o/r"}
            with mock.patch.object(commands, "github", lambda s: "o/r"), mock.patch.object(github, "pr_push", lambda *a: None), \
                    mock.patch.object(github.rebased_push, "RETRY_S", 0), \
                    mock.patch.object(github, "gh", lambda *a, cwd=None, said=said: (False, "", said)), \
                    self.assertRaises(github.Unsaid) as e:
                commands.finalize(self.store, self.task)
            self.assertIn("isn't Ready until it does", str(e.exception))
            self.assertEqual(self.task["state"], "running", said)

    def held_ready(self, gh, push=lambda *a: None):
        """finalize() on a task handed in without review, its pull request #4 already open; gh and pr_push faked."""
        from shepherdr_task import github, rebased_push
        self.task["pr"], self.task["state"] = {"number": 4, "repo": "o/r", "url": "https://x/pull/4"}, "running"
        with mock.patch.object(commands, "github", lambda s: "o/r"), mock.patch.object(github, "pr_push", push), \
                mock.patch.object(github, "gh", gh), mock.patch.object(rebased_push, "RETRY_S", 0), \
                mock.patch("shepherdr_task.merge_guard.edited", lambda t: None):
            return commands.finalize(self.store, self.task)

    def test_a_failed_push_or_lookup_never_makes_a_hand_in_ready(self):
        """dmalis/shepherdr#548's last comment: GitHub failing a step before the description's own (its state lookup, a
        push) still let an unreviewed hand-in go Ready, so Accept could merge it without its "No review ran" line."""
        from shepherdr_task import github, ghbudget
        from shepherdr_task.base import Fail
        self.refuse()
        self.reviewed(without="Ready without review")

        def refuse_push(*a):
            raise Fail("Couldn't push task/x: the remote hung up")
        for push in (refuse_push, lambda *a: (_ for _ in ()).throw(Fail(f"{ghbudget.LIMIT}: API rate limit exceeded"))):
            with self.assertRaises(github.Unsaid) as e:
                self.held_ready(lambda *a, cwd=None: (True, "OPEN", ""), push)
            self.assertIn("isn't Ready until its pull request says no review ran", str(e.exception))
            self.assertEqual(self.task["state"], "running", "never Ready, so never Accepted")

    def test_a_refused_edit_of_herdrs_own_description_is_no_ready(self):
        """Review round 1: a description Herdr wrote got the line inside its new text, so GitHub refusing that edit read
        as nothing missing, and the hand-in went Ready without the line on GitHub."""
        from shepherdr_task import github
        self.refuse()
        self.reviewed(without="Ready without review")
        mine = f"{github.MARK_START}\n## Summary\n\nSays fixed\n{github.MARK_END}"

        def gh(*args, cwd=None):
            if args[:2] == ("pr", "view") and "state" in args:
                return True, "OPEN", ""
            if args[:2] == ("pr", "view"):
                return True, mine, ""
            if args[:2] == ("pr", "edit"):
                return False, "", "HTTP 503"
            return True, "", ""
        with self.assertRaises(github.Unsaid) as e:
            self.held_ready(gh)
        self.assertIn("Couldn't add the no-review line to pull request #4 (GitHub refused the edit)", str(e.exception))
        self.assertEqual(self.task["state"], "running")

    def test_an_unreachable_github_never_makes_a_hand_in_ready(self):
        """Review round 1: GitHub not answering the repo lookup (gh repo view's 503) skipped the pull request step, and the
        hand-in went Ready with a warning, its saved pull request open to Accept."""
        from shepherdr_task import github
        self.refuse()
        self.reviewed(without="Ready without review")
        self.task["pr"], self.task["state"] = {"number": 4, "repo": "o/r", "url": "https://x/pull/4"}, "running"
        with mock.patch.object(commands, "github", lambda s: None), \
                mock.patch.object(commands, "github_unreachable", lambda s: "HTTP 503"), \
                self.assertRaises(github.Unsaid) as e:
            commands.finalize(self.store, self.task)
        self.assertIn("Couldn't reach GitHub to open its pull request: HTTP 503", str(e.exception))
        self.assertIn("isn't Ready until its pull request says no review ran", str(e.exception))
        self.assertEqual(self.task["state"], "running")
        # the final check: gh not signed in reads as a repo without GitHub (github() None, nothing unreachable), yet its
        # saved pull request stays open there
        with mock.patch.object(commands, "github", lambda s: None), \
                mock.patch.object(commands, "github_unreachable", lambda s: None), \
                mock.patch.object(commands, "repo_archived", lambda s: None), \
                self.assertRaises(github.Unsaid) as e:
            commands.finalize(self.store, self.task)
        self.assertIn("Couldn't ask GitHub about its pull request #4", str(e.exception))
        self.assertEqual(self.task["state"], "running")
        # the last final check: signed in again, the next ready asks GitHub again instead of the hour's kept "no GitHub"
        from shepherdr_task import base
        self.store.data["github"] = {"repo": None, "at": base.now(), "from": "o/r"}
        asked = []

        def gh(*args, cwd=None):
            asked.append(args[:2])
            if args[:2] == ("repo", "view"):
                return True, json.dumps({"nameWithOwner": "o/r", "isArchived": False}), ""
            if args[:2] == ("pr", "view") and "state" in args:
                return True, "OPEN", ""
            if args[:2] == ("pr", "view"):
                return True, "Mine.", ""
            return True, "", ""
        with mock.patch.object(github, "pushed_repo", lambda folder: "o/r"), mock.patch.object(github, "gh", gh), \
                mock.patch.object(github.shutil, "which", lambda name: "/usr/bin/gh"), \
                mock.patch.object(github, "pr_push", lambda *a: None), \
                mock.patch("shepherdr_task.merge_guard.edited", lambda t: None):
            commands.finalize(self.store, self.task)
        self.assertIn(("repo", "view"), asked)
        self.assertEqual(self.store.data["github"]["repo"], "o/r")
        self.assertEqual(self.task["state"], "ready")

    def test_a_one_off_lookup_failure_is_looked_at_again(self):
        """A 503 from GitHub for the state lookup is asked once more, a few seconds later; the description then gets its
        line and the hand-in goes Ready."""
        self.refuse()
        self.reviewed(without="Ready without review")
        views, sent = [], []

        def gh(*args, cwd=None):
            if args[:2] == ("pr", "view") and "state" in args:
                views.append(args)
                return (False, "", "HTTP 503") if len(views) == 1 else (True, "OPEN", "")
            if args[:2] == ("pr", "view"):
                return True, "Mine.", ""
            if args[:2] == ("pr", "edit"):
                sent.append(args[args.index("--body") + 1])
            return True, "", ""
        self.held_ready(gh)
        self.assertEqual(len(views), 2)
        self.assertIn("No review ran", sent[-1])
        self.assertEqual(self.task["state"], "ready")

    def test_a_lookup_refused_for_the_request_limit_says_when_to_try_again(self):
        """GitHub's request limit isn't asked again at once (it only spends the budget): ready fails with when it resets."""
        from shepherdr_task import github, ghbudget
        self.refuse()
        self.reviewed(without="Ready without review")
        views = []

        def gh(*args, cwd=None):
            views.append(args)
            return False, "", "API rate limit exceeded"
        with mock.patch.object(ghbudget, "reset_at", lambda: 1_900_000_000_000), self.assertRaises(github.Unsaid) as e:
            self.held_ready(gh)
        self.assertEqual(len(views), 1, "not asked again inside the limit")
        self.assertIn(f"run ready again after {ghbudget.clock(1_900_000_000_000)}", str(e.exception))
        self.assertEqual(self.task["state"], "running")

    def test_no_hand_in_without_a_refused_reviewer(self):
        from shepherdr_task.base import Fail
        self.commit("fixed")
        with self.assertRaises(Fail) as e:
            self.reviewed(without="Ready without review")
        self.assertIn("wasn't refused", str(e.exception))
        self.reviewed()
        with self.assertRaises(Fail) as e:
            self.reviewed(without="Ready without review")
        self.assertIn("is still running", str(e.exception))
        self.assertNotIn("review_without", self.task)

    def test_handed_in_without_review_never_merges_on_its_own(self):
        from shepherdr_task import review_risk
        a, *_ = self.refuse()
        self.reviewed(without="Ready without review")
        self.task["head"] = a
        with mock.patch.object(commands, "review_limits", lambda *x: (True, 2)):
            self.assertEqual(review_risk.policy(self.store, self.task, "auto"), "ask")
            self.assertIn("no review ran", self.task["risk_held"]["why"])
            self.assertEqual(review_risk.policy(self.store, self.task, "ask"), "ask")

    # ---- feedback c9ffcc8272: a design round before building --------------------------------------------------------

    def design(self, words="Plan: say fixed on retry too."):
        path = os.path.join(self.root, "design.md")
        with open(path, "w") as f:
            f.write(words)
        return path

    def test_a_refused_design_reviewer_starts_again_only_on_the_persons_go_ahead(self):
        """#578: a dispute's --report never counts as the person's go-ahead, in a design round either."""
        self.commit("base")
        d = self.design()
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail):
            self.reviewed(design=d, go_ahead="Try it.")   # nothing was refused yet
        self.assertNotIn("review_launches", self.task)
        self.reviewed(design=d)
        self.answer(self.launch(), None, end="error")
        v, text = self.reviewed(design=d)
        self.assertIn('--go-ahead "<their own words>"', text)
        n = len(self.task["review_launches"])
        with self.assertRaises(Fail):
            self.reviewed(design=d, report="The design is fine as it is.")
        with self.assertRaises(Fail):
            self.reviewed(design=d, go_ahead="   ")   # blank words are no one's go-ahead
        self.assertEqual(len(self.task["review_launches"]), n)
        v, text = self.reviewed(design=d, go_ahead="The person: try again.")
        self.assertIn("started your design reviewer", text)
        self.assertEqual(len(self.task["review_launches"]), n + 1)

    def test_a_design_round_is_started_waited_on_and_recorded_apart_from_review_rounds(self):
        self.commit("base")
        d = self.design()
        v, text = self.reviewed(design=d)
        row = self.launch()
        self.assertIn("started your design reviewer shep-1-review-design", text)
        self.assertIn("wait-for shep-1-review-design --timeout 540", text)
        hc = self.start_args()
        self.assertEqual(hc[hc.index("--name") + 1], "shep-1-review-design")
        self.assertIn("shepherdr.role=reviewer", hc)
        self.assertIn("--outlive-parent", hc)
        self.assertIn(f"shepherdr.review.design={os.path.abspath(d)}", hc)
        # final check: the watchdog's retry words name the design file, not a placeholder
        from shepherdr_task import reviewers
        k = {"address": "t9", "name": "shep-1-review-design",
             "labels": {"shepherdr.review": row["id"], "shepherdr.review.design": os.path.abspath(d)}}
        self.assertIn(f"reviewed SHEP-1 --design {os.path.abspath(d)}`", reviewers.message(k, "frozen", "", True))
        self.assertTrue(row["design"])
        with open(row["prompt"]) as f:
            prompt = f.read()
        self.assertTrue(prompt.startswith(f"Review {row['id']} of"), prompt[:80])
        self.assertIn(row["design_file"], prompt)
        with open(row["design_file"]) as f:
            self.assertEqual(f.read(), "Plan: say fixed on retry too.", "the copy this round reads")
        # a code round is its own: a running design round never blocks or stands for one
        self.assertIsNone(review_records.running(self.task))
        v, text = self.reviewed(design=d)
        self.assertIn("hasn't finished its answer yet", text)
        self.answer(row, "1. major: retry also needs the error page.\nVerdict: must fix")
        v, text = self.reviewed(design=d)
        self.assertIn("design round 1 recorded", text)
        self.assertIn("It uses none of your review rounds. Its verdict: must fix", text)
        [rec] = self.task["design_reviews"]
        self.assertEqual((rec["verdict"], rec["design"], rec["file"]), ("must_fix", True, os.path.basename(row["design_file"])))
        self.assertEqual((self.task.get("reviews"), commands.rounds_used(self.task)), (None, 0))
        v, text = self.reviewed(design=d)
        self.assertIn("already reviewed this design", text)
        # the code's own round 1 after it
        v, text = self.reviewed()
        self.assertIn("(round 1 of 2", text)

    def test_design_rounds_are_bounded(self):
        from shepherdr_task import review_design
        from shepherdr_task.base import Fail
        self.commit("base")
        self.task["design_reviews"] = [{"hash": str(i), "verdict": "clear"} for i in range(review_design.ROUNDS)]
        with self.assertRaises(Fail) as e:
            self.reviewed(design=self.design())
        self.assertIn("has had its 3 design rounds", str(e.exception))


class LaterRoundsReadTheirOwnChange(unittest.TestCase):
    """dmalis/shepherdr#578: a round after the first gets every earlier round (its commit, verdict, findings and its
    worker's --answer) and diffs only the task's own change since the last reviewed commit, main's changes from a rebase
    or a merge taken out; on ReviewedStartsAndRecords' throwaway repo, task and fakes (its setUp, reused)."""

    setUp = ReviewedStartsAndRecords.setUp
    git, commit, reviewed, answer = (ReviewedStartsAndRecords.git, ReviewedStartsAndRecords.commit,
                                     ReviewedStartsAndRecords.reviewed, ReviewedStartsAndRecords.answer)

    def main_moves(self, name="main-only.txt", words="main's own change\n"):
        """Another task merged into main meanwhile: a commit of main's own."""
        main = self.store.loc["folder"]
        with open(os.path.join(main, name), "w") as f:
            f.write(words)
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", f"main: {name}")
        return self.git(main, "rev-parse", "HEAD")

    def round_one(self, words="1. major: retry breaks.\nVerdict: must fix"):
        a = self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], words)
        v, text = self.reviewed()
        return a, text

    def prompt(self):
        return self.hc.calls[-1][-1]

    def diff_in(self, prompt):
        """The diff command the prompt gives its reviewer, run as it would run it."""
        cmd = prompt.split("review only the task's own change since, `", 1)[1].split("`", 1)[0]
        args = cmd.split()
        self.assertEqual(args[:3], ["git", "-C", self.wt])
        return subprocess.run(args, capture_output=True, text=True, check=True).stdout

    def covers(self, prompt):
        return prompt.split("It covers", 1)[1].split("\n\n", 1)[0]

    def test_after_a_rebase_onto_a_moved_main_only_the_tasks_fix_is_read(self):
        a, text = self.round_one()
        self.assertIn("When you start the next round, say what you changed for each finding", text)
        self.assertIn('--answer "<each finding: what you changed, or why not>"', text)
        self.main_moves()
        self.git(self.wt, "rebase", "-q", "main")
        self.assertFalse(subprocess.run(["git", "-C", self.wt, "merge-base", "--is-ancestor", a, "HEAD"]).returncode == 0)
        b = self.commit("the fix")
        v, text = self.reviewed(answer="Retry now waits: login.txt's last line.")
        prompt = self.prompt()
        self.assertIn(f"on commit {b[:7]} (round 2 of 2", text)
        # 1: the earlier round, the commit it read, its verdict and findings, and the worker's answer to them
        self.assertIn(f"Round 1, on commit {a[:12]}, verdict: must fix. Its findings (its reviewer's own words):\n1. major: "
                      "retry breaks.\nVerdict: must fix\nYour worker's own words on them (what it changed, or why not):\n"
                      "Retry now waits: login.txt's last line.", prompt)
        self.assertEqual(self.task["reviews"][0]["answer"], "Retry now waits: login.txt's last line.", "kept for later rounds")
        self.assertNotIn("its reasons, not a reviewer's", prompt, "an answer is no dispute")
        # 2: only the task's own change since, main's new file taken out, and the commits it covers
        self.assertIn(f"The last recorded round, round 1, was on {a[:12]}", prompt)
        self.assertIn("is a tree Herdr wrote", prompt)
        diff = self.diff_in(prompt)
        self.assertIn("+the fix", diff)
        self.assertNotIn("main-only.txt", diff)
        self.assertNotIn("+fixed", diff, "the change round 1 read isn't read again")
        self.assertNotIn("main-only.txt", prompt, "nor in its stat")
        self.assertEqual(self.covers(prompt), " the task's own commits since that round, newest first (rebased copies of ones "
                         f"it read left out):\n{b[:12]} the fix", "not round 1's rebased commit, not main's")
        self.assertNotIn("range-diff", prompt)

    def test_a_local_main_ahead_of_a_stale_remote_is_the_base(self):
        main = self.store.loc["folder"]
        self.git(main, "update-ref", "refs/remotes/origin/main", self.git(main, "rev-parse", "main"))  # fetched at the start
        a, _ = self.round_one()
        self.main_moves()   # merged here, origin/main not fetched since
        self.git(self.wt, "rebase", "-q", "main")
        b = self.commit("the fix")
        self.reviewed(answer="Fixed retry.")
        prompt = self.prompt()
        self.assertNotIn("main-only.txt", self.diff_in(prompt))
        self.assertNotIn("main:", self.covers(prompt))
        self.assertIn(f"{b[:12]} the fix", self.covers(prompt))

    def test_after_a_merge_of_main_only_the_tasks_fix_is_read(self):
        a, _ = self.round_one()
        self.main_moves()
        self.git(self.wt, "merge", "-q", "--no-ff", "-m", "Merge main", "main")
        b = self.commit("the fix")
        self.reviewed(answer="Fixed retry.")
        prompt = self.prompt()
        diff = self.diff_in(prompt)
        self.assertIn("+the fix", diff)
        self.assertNotIn("main-only.txt", diff)
        covers = self.covers(prompt)
        self.assertIn(f"{b[:12]} the fix", covers)
        self.assertNotIn("main:", covers, "main's own commit isn't the task's")
        self.assertIn("Merge main (a merge)", covers, "its conflict resolutions are in the diff")

    def test_a_fix_made_in_a_merge_is_named(self):
        a, _ = self.round_one()
        self.main_moves()
        self.git(self.wt, "merge", "-q", "--no-commit", "main")
        with open(os.path.join(self.wt, "login.txt"), "a") as f:
            f.write("fixed in the merge\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", "Merge main, with the retry fix")
        m = self.git(self.wt, "rev-parse", "HEAD")
        self.reviewed(answer="Fixed retry in the merge.")
        prompt = self.prompt()
        self.assertIn("+fixed in the merge", self.diff_in(prompt))
        self.assertNotIn("main-only.txt", self.diff_in(prompt))
        self.assertIn(f"{m[:12]} Merge main, with the retry fix (a merge)", self.covers(prompt))
        self.assertNotIn("No commit of the task's own is new", prompt)

    def test_a_file_in_another_encoding_never_stops_the_next_round(self):
        with open(os.path.join(self.wt, "legacy.txt"), "wb") as f:
            f.write("caf\xe9 cr\xe8me\n".encode("latin-1"))
        a, _ = self.round_one()
        self.main_moves()
        self.git(self.wt, "rebase", "-q", "main")
        b = self.commit("the fix")
        v, text = self.reviewed(answer="Fixed retry.")
        self.assertIn(f"started your reviewer shep-1-review on commit {b[:7]}", text)
        self.assertEqual(self.covers(self.prompt()).split("\n")[1:], [f"{b[:12]} the fix"], "matched by its bytes' patch id")

    def test_the_final_check_after_a_rebase_reads_only_the_last_fix(self):
        self.rounds = 1
        a, _ = self.round_one()
        self.main_moves()
        self.git(self.wt, "rebase", "-q", "main")
        b = self.commit("the fix")
        self.task["reviews"][0]["answer"] = "Fixed retry."
        prompt = review_records.prompt_for(self.store, self.task, self.wt, b, "rv-final", 2, 1, final=True)
        self.assertIn("the final check (", prompt)
        self.assertIn(f"Round 1, on commit {a[:12]}, verdict: must fix.", prompt)
        self.assertIn("Your worker's own words on them (what it changed, or why not):\nFixed retry.", prompt)
        diff = self.diff_in(prompt)
        self.assertIn("+the fix", diff)
        self.assertNotIn("main-only.txt", diff)
        # a second final check lists both earlier rounds, oldest first
        self.task["reviews"].append({"round": 2, "result": "report", "head": b, "launch": "rv-f1", "final": True,
                                     "verdict": "must_fix", "text": "1. major: the fix forgets the log.\nVerdict: must fix",
                                     "at": self.task["reviews"][0]["at"] + 1})
        c = self.commit("the log")
        prompt = review_records.prompt_for(self.store, self.task, self.wt, c, "rv-final2", 2, 1, final=True,
                                           answer="Logged it.")
        self.assertLess(prompt.index(f"Round 1, on commit {a[:12]}"), prompt.index(f"The final check, on commit {b[:12]}"))
        self.assertIn("1. major: the fix forgets the log.\nVerdict: must fix\nYour worker's own words on them (what it "
                      "changed, or why not):\nLogged it.", prompt)
        self.assertIn(f"The last recorded round, the final check, was on {b[:12]}: review only the task's own change since, "
                      f"`git -C {self.wt} diff {b}..{c}`", prompt)

    def test_long_earlier_findings_are_never_cut_out_of_reach(self):
        end = "\n9. major: the one at the very end.\nVerdict: must fix"
        a, _ = self.round_one("1. major: x.\n" + "detail " * 1000 + end)
        self.assertIn("the one at the very end", self.task["reviews"][0]["text"])
        b = self.commit("fix 1")
        self.reviewed(answer="Fixed x and the end one.")
        self.answer(self.task["review_launches"][-1], "1. major: y.\n" + "more " * 4000 + "\nVerdict: must fix")
        self.reviewed()
        self.rounds = 3
        c = self.commit("fix 2")
        long_answer = "1. Fixed y: " + "because " * 1150 + "\n9. Fixed the ninth too."   # over 9,000 characters
        self.reviewed(answer=long_answer)
        prompt = self.prompt()
        self.assertIn(f"at commit {c}", prompt.split("\n", 1)[0])
        for w in ("the one at the very end", "Fixed x and the end one.", long_answer):
            self.assertIn(w, prompt, "every earlier round and answer in full, round 1 too")
        self.assertNotIn("(cut)", prompt)
        self.assertEqual(self.task["reviews"][1]["answer"], long_answer, "kept whole")
        # more than a prompt holds (many rounds): all of it in a file the prompt names, the newest beside it
        with mock.patch.object(review_since, "INLINE_MAX", 10000):
            prompt = review_records.prompt_for(self.store, self.task, self.wt, c, "rv-long", 3, 3, answer=long_answer)
        path = os.path.join(self.task["tmp"], "review-rv-long-earlier.md")
        self.assertIn(f"Every earlier round, word for word with your worker's answers, is in {path}", prompt)
        with open(path) as f:
            whole = f.read()
        for w in ("the one at the very end", "Fixed x and the end one.", long_answer, "more more"):
            self.assertIn(w, whole)
        self.assertIn(f"In short:\nRound 1, on commit {a[:12]}, verdict: must fix.\n\nThe newest:", prompt)
        self.assertIn(f"Round 2, on commit {b[:12]}, verdict: must fix. Its findings", prompt)
        self.assertIn("(cut here: the rest is in the file above)", prompt, "its start here, all of it in the file")
        self.assertLess(len(prompt), 100000, "one argument of hc run")

    def test_an_answer_never_starts_a_refused_reviewer_again(self):
        a, _ = self.round_one()
        b = self.commit("the fix")
        self.reviewed(answer="Changed retry.")
        self.answer(self.task["review_launches"][-1], None, end="error")
        v, text = self.reviewed()
        self.assertIn("which can be its provider refusing it", text)
        starts = len([c for c in self.hc.calls if c[:2] == ["hc", "run"]])
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail) as e:
            self.reviewed(answer="Changed retry.")
        self.assertIn("doesn't start it again on its own", str(e.exception))
        self.assertEqual(len([c for c in self.hc.calls if c[:2] == ["hc", "run"]]), starts)

    def test_a_dispute_never_starts_a_refused_reviewer_again_only_the_persons_go_ahead(self):
        """Found by this task's final check, older than it: a dispute's --report counted as the person's go-ahead."""
        a, _ = self.round_one()
        dispute = "The finding reads an old file."
        self.reviewed(report=dispute)   # round 2, on the same commit, with the worker's reasons
        self.assertIn(dispute, self.prompt())
        self.answer(self.task["review_launches"][-1], None, end="error")
        v, text = self.reviewed()
        self.assertIn('--go-ahead "<their own words>"', text)
        starts = len([c for c in self.hc.calls if c[:2] == ["hc", "run"]])
        from shepherdr_task.base import Fail
        for words in ({"report": dispute}, {"report": "Another reason."}, {"answer": "Fixed it."}):
            with self.assertRaises(Fail) as e:
                self.reviewed(**words)   # the same command again, or other words of its own
            self.assertIn("doesn't start it again on its own", str(e.exception))
        self.assertEqual(len([c for c in self.hc.calls if c[:2] == ["hc", "run"]]), starts)
        # the command Herdr printed, word for word: no --report, yet the dispute the refused start was for goes on
        self.assertIn("--go-ahead \"<their own words>\"", text)
        v, text = self.reviewed(go_ahead="  The person: try it again. ")
        self.assertIn("started your reviewer", text)
        self.assertEqual(self.task["review_launches"][-1]["go_ahead"], "The person: try it again.")
        self.assertIn(dispute, self.prompt(), "the dispute still goes with it")

    def test_a_go_ahead_with_no_refused_reviewer_is_refused(self):
        self.commit("fixed")
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail) as e:
            self.reviewed(go_ahead="Try again.")
        self.assertIn("--go-ahead is only for after a reviewer that ended in an error", str(e.exception))
        self.assertNotIn("review_launches", self.task)
        self.reviewed()
        self.answer(self.task["review_launches"][-1], None, end="error")
        self.reviewed()
        n = len(self.task["review_launches"])
        with self.assertRaises(Fail):
            self.reviewed(go_ahead="   ")   # blank words are no one's go-ahead
        self.assertEqual(len(self.task["review_launches"]), n)

    def test_an_answer_too_long_to_keep_whole_is_refused_before_anything_starts(self):
        """The last final check: a 51,091-character answer lost its last finding's reply. Never cut: refused."""
        self.round_one()
        self.commit("the fix")
        starts = len([c for c in self.hc.calls if c[:2] == ["hc", "run"]])
        too_long = "1. Fixed: " + "x" * review_since.ANSWER_MAX + "\n9. The last one."
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail) as e:
            self.reviewed(answer=too_long)
        self.assertIn("Nothing was started", str(e.exception))
        self.assertEqual(len([c for c in self.hc.calls if c[:2] == ["hc", "run"]]), starts)
        self.assertNotIn("answer", self.task["reviews"][-1])
        whole = "1. Fixed: " + "x" * (review_since.ANSWER_MAX - 40) + "\n9. The last one."
        self.reviewed(answer=whole)
        self.assertEqual(self.task["reviews"][-1]["answer"], whole, "at the limit, kept whole")
        # about 50 KB: past what goes inline, so its reviewer reads it from the earlier-rounds file, every reply in it
        row = self.task["review_launches"][-1]
        path = os.path.join(self.task["tmp"], f"review-{row['id']}-earlier.md")
        self.assertIn(path, self.prompt())
        with open(path) as f:
            self.assertIn(whole, f.read(), "the whole answer, the last finding's reply too")

    def test_with_no_temp_folder_a_long_answer_is_refused_never_cut(self):
        """Round 2's finding: with no task temp folder, a 31,542-character answer reached its reviewer cut."""
        self.round_one()
        self.commit("the fix")
        self.task["tmp"] = None
        starts = len([c for c in self.hc.calls if c[:2] == ["hc", "run"]])
        long_answer = "1. Fixed: " + "y" * 31500 + "\n9. The last one."
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail) as e:
            self.reviewed(answer=long_answer)
        self.assertIn("no temp folder", str(e.exception))
        self.assertEqual(len([c for c in self.hc.calls if c[:2] == ["hc", "run"]]), starts)
        self.assertNotIn("answer", self.task["reviews"][-1])
        short = "1. Fixed y.\n9. The last one."
        self.reviewed(answer=short)
        self.assertIn(short, self.prompt(), "a short one goes inline, whole")

    def test_a_go_ahead_on_a_dispute_started_before_the_update_says_to_add_the_report(self):
        """A refused launch from before #578 kept no dispute: the retry says to give it again, never silence."""
        self.round_one()
        self.reviewed(report="The finding reads an old file.")
        row = self.task["review_launches"][-1]
        row.pop("dispute", None)   # as a launch from before this change
        self.answer(row, None, end="error")
        self.reviewed()
        n = len(self.task["review_launches"])
        v, text = self.reviewed(go_ahead="The person: try again.")
        self.assertIn("Nothing was started", text)
        self.assertIn('--go-ahead "<their own words>" --report', text)
        self.assertEqual(len(self.task["review_launches"]), n)

    def test_a_change_that_wont_go_onto_the_new_main_falls_back_and_says_so(self):
        a, _ = self.round_one()
        self.main_moves("login.txt", "main's own login\n")   # the same file, so round 1's change conflicts with it
        r = subprocess.run(["git", "-C", self.wt, "rebase", "main"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, "the rebase conflicts")
        with open(os.path.join(self.wt, "login.txt"), "w") as f:
            f.write("main's own login\nfixed\n")
        self.git(self.wt, "add", "login.txt")
        subprocess.run(["git", "-C", self.wt, "-c", "core.editor=true", "rebase", "--continue"], capture_output=True,
                       check=True)
        b = self.commit("the fix")
        self.reviewed(answer="Fixed retry.")
        prompt = self.prompt()
        self.assertIn(f"`git -C {self.wt} diff {a}..{b}`", prompt)
        self.assertIn("main's own changes couldn't be taken out of this diff (the last reviewed change doesn't go onto the "
                      "new base cleanly)", prompt)
        self.assertIn(f"`git -C {self.wt} range-diff main {a} {b}`", prompt)
        self.assertIn(f"Round 1, on commit {a[:12]}, verdict: must fix.", prompt, "its findings are there all the same")

    def test_a_first_round_names_its_commits(self):
        a = self.commit("fixed")
        self.reviewed()
        self.assertIn(f"It covers the task's own commits, newest first:\n{a[:12]} fixed\n", self.prompt())
        self.assertNotIn("The earlier rounds", self.prompt())


class AnOrphanedReviewerIsStillAHelper(unittest.TestCase):
    """dmalis/shepherdr#544: its parent ended (a restart), a reviewer is still its task's helper, never a second worker;
    its news goes to the task's new worker, and it ends with the task."""

    def setUp(self):
        from shepherdr_task import agents
        self.agents = agents
        self.terms = {"t2": {"address": "t2", "state": "live", "parent": "a1", "labels": {}},           # the new worker
                      "t9": {"address": "t9", "state": "live", "parent": "t1", "labels": {}},           # its old reviewer
                      "t1": {"address": "t1", "state": "finished", "labels": {}}}
        full = {"t9": {"shepherdr.role": "reviewer", "shepherdr.task": "f#1"}, "t2": {"shepherdr.role": "worker", "shepherdr.task": "f#1"}}

        def hc_json(*a):
            if a[0] == "ls":   # hc ls gives no labels
                return {"terminals": [dict(t, labels={}) for t in self.terms.values()]}
            t = self.terms.get(a[1])
            return dict(t, labels=full.get(a[1], {})) if t else None
        p = mock.patch.object(agents, "hc_json", hc_json)
        p.start()
        self.addCleanup(p.stop)

    def test_it_is_a_helper_and_an_orphan(self):
        self.assertEqual([k["address"] for k in self.agents.live_agents("f#1")], ["t2"])
        self.assertEqual([k["address"] for k in self.agents.live_helpers("f#1")], ["t9"])
        self.assertEqual([k["address"] for k in self.agents.orphans("f#1")], ["t9"])

    def test_its_news_goes_to_the_new_worker(self):
        k = dict(self.terms["t9"], labels={"shepherdr.task": "f#1"})
        self.assertEqual(self.agents.owner_of(k), "t2")
        self.terms["t1"]["state"] = "live"
        self.assertEqual(self.agents.owner_of(k), "t1", "its own parent while it lives")


class EachReviewerOnItsOwn(unittest.TestCase):
    """dmalis/shepherdr#730 slice 1 (review_slots.py): a round with two reviewers side by side records each on its own;
    the round passes only when every one passes; a missing or failed one never passes and never uses a round, and only
    it runs again; one its provider may have refused stays the person's, the other's result kept."""

    git = ReviewedStartsAndRecords.git
    commit = ReviewedStartsAndRecords.commit
    reviewed = ReviewedStartsAndRecords.reviewed

    def setUp(self):
        ReviewedStartsAndRecords.setUp(self)
        # Settings' live check at the person's go-ahead (review_slots.live_command): each CLI as it finds it now
        self.live = {"codex": ("codex -m a", None, "a"), "claude": ("claude -m b", None, "b")}
        p = mock.patch("shepherdr_task.review_slots.live_command", lambda s, t, a: self.live.get(a, (None, "not here.", None)))
        p.start()
        self.addCleanup(p.stop)

    def two(self):
        self.task["review_reviewers"] = [{"agent": "codex", "command": "codex -m a"}, {"agent": "claude", "command": "claude -m b"}]
        return self.commit("fixed")

    def rows(self):
        """The newest launch of each slot, by slot."""
        out = {}
        for x in self.task.get("review_launches") or []:
            out[x.get("slot")] = x
        return out

    def answer(self, row, words, end="complete"):
        """That reviewer's own log (found by its launch id) and hc's turn 1."""
        with open(row["prompt"]) as f:
            prompt = f.read()
        row["log"] = write(os.path.join(self.root, f"{row['id']}.jsonl"), codex_rows(prompt, words, end, cwd=self.wt))
        self.hc.terms[row["address"]].update(turn=1, status={"state": "idle" if end != "error" else "error"})

    def starts(self):
        return [c for c in self.hc.calls if c[:3] == ["hc", "run", "--bg"]]

    def test_two_reviewers_start_side_by_side_on_the_same_commit(self):
        a = self.two()
        v, text = self.reviewed()
        r = self.rows()
        self.assertEqual((r[1]["name"], r[2]["name"]), ("shep-1-review", "shep-1-review-2"), "upstream's worker.md names")
        self.assertEqual((r[1]["sha"], r[2]["sha"], r[1]["agent"], r[2]["agent"]), (a, a, "codex", "claude"))
        self.assertEqual([c[c.index("--") + 1:][0] for c in self.starts()], ["codex", "claude"], "each its own Reviewer line")
        self.assertIn("started your reviewers on commit", text)
        self.assertIn("shep-1-review-2", text)
        self.assertEqual(v["slots"], "Codex still reviewing; Claude Code still reviewing")
        self.assertNotIn("reviews", self.task)

    def test_both_pass_and_the_round_passes(self):
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Nothing at or above major.\nRisky change: no\nVerdict: nothing to fix")
        v, text = self.reviewed()
        self.assertNotIn("reviews", self.task, "one reviewer's answer is no round")
        self.assertIn("Codex passed; Claude Code still reviewing", text)
        self.assertEqual(self.hc.terms[r[1]["address"]]["state"], "finished", "its result kept, then it ended")
        self.answer(r[2], "Fine.\nAsk me first: none\nVerdict: nothing to fix")
        v, text = self.reviewed()
        [rec] = self.task["reviews"]
        # dmalis/shepherdr#730: a task briefed since asks for the Ask me first line; one reviewer gave none: held as a yes
        self.assertEqual((rec["round"], rec["head"], rec["verdict"], rec["ask_first"]), (1, a, "clear", None))
        self.assertNotIn("risk", rec)
        self.assertEqual([x["ask_first"] for x in rec["slots"]], [None, []])
        self.assertEqual([(x["agent"], x["outcome"], x["head"]) for x in rec["slots"]],
                         [("codex", "passed", a), ("claude", "passed", a)])
        self.assertTrue(all("against main" in x["covered"] for x in rec["slots"]), rec["slots"])
        self.assertEqual(commands.rounds_used(self.task), 1)
        self.assertIn("round's verdict (must fix when any reviewer's is): nothing to fix", text)
        self.task["head"] = a
        self.assertIsNone(review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False))
        from shepherdr_task import review_without
        self.assertIn("Reviewers (round 1, commit", review_without.with_note("- did it", self.task))
        self.assertIn("Codex passed; Claude Code passed.", review_without.with_note("- did it", self.task))

    def test_one_must_fix_makes_the_round_need_fixes(self):
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Ask me first: none\nVerdict: nothing to fix")
        self.answer(r[2], "1. major: the retry loses the login.\nAsk me first: sign-in; payments\nVerdict: must fix")
        v, text = self.reviewed()
        [rec] = self.task["reviews"]
        self.assertEqual(rec["verdict"], "must_fix")
        self.assertEqual(rec["ask_first"], ["sign-in", "payments"], "every item any reviewer named")
        self.assertIn("the retry loses the login", rec["text"])
        self.assertIn("Codex passed; Claude Code found what must be fixed", text)
        self.task["head"] = a
        self.assertIn(f"must be fixed on {a[:7]}", review_records.refusal(self.store, self.task, self.wt,
                                                                          commands.review_refusal, lambda *x: False))

    def test_a_missing_answer_reruns_only_that_reviewer_and_uses_no_round(self):
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.hc.terms[r[2]["address"]].update(state="finished")   # it ended with no answer in its log
        v, text = self.reviewed()
        self.assertEqual(len(self.starts()), 2, "the Assistant's check: never started again on its own")
        self.assertNotIn("reviews", self.task)
        self.assertEqual(commands.rounds_used(self.task), 0, "a missing reviewer never uses a round")
        self.assertIn("Codex passed; Claude Code ended without a verdict", text)
        self.assertIn("is the person's", text)
        self.assertIn("--go-ahead", text)
        # only the person's word reruns it: only that reviewer, on the round's own commit
        v, text = self.reviewed(go_ahead="Try Claude once more", reviewer=["claude"])
        again = self.rows()[2]
        self.assertNotEqual(again["id"], r[2]["id"])
        self.assertEqual((again["sha"], again["name"]), (a, "shep-1-review-2"), "on the round's own commit")
        self.assertEqual(len(self.starts()), 3)
        # a missing verdict line is no pass either: the person's again
        self.answer(again, "Looks fine to me.")
        v, text = self.reviewed()
        self.assertNotIn("reviews", self.task)
        self.assertEqual(len(self.starts()), 3)
        self.assertIn("Claude Code (it gave no Verdict line) is the person's", text)
        v, text = self.reviewed(go_ahead="Try Claude once more", reviewer=["claude"])
        self.assertEqual(len(self.starts()), 4)
        self.answer(self.rows()[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        [rec] = self.task["reviews"]
        self.assertEqual((rec["round"], rec["verdict"]), (1, "clear"))
        self.assertEqual(commands.rounds_used(self.task), 1)

    def test_a_refused_reviewer_waits_for_the_person_and_the_others_result_is_kept(self):
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], None, end="error")   # an error before its findings: maybe its provider refusing it
        v, text = self.reviewed()
        self.assertIn("Claude Code (it ended in an error) is the person's: Herdr doesn't start it again on its own and no "
                      "other reviewer stands in; it keeps Codex's result", text)
        self.assertIn("--go-ahead \"<their own words>\" --reviewer claude`", text)
        self.assertIn("--without \"<their own words>\" --reviewer claude`", text)
        self.assertEqual(len(self.starts()), 2, "never started again on its own")
        v, text = self.reviewed()
        self.assertEqual(len(self.starts()), 2, "not on a second reviewed either")
        self.assertNotIn("reviews", self.task)
        rnd = self.task["review_round"]
        self.assertEqual([x["state"] for x in rnd["slots"]], ["passed", "refused"])
        self.task["head"] = a
        why = review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False)
        self.assertIn("is the person's", why)
        # the person's word to go on without it: the round is Codex's, recorded with the waiver
        with self.assertRaises(Exception) as e:
            self.reviewed(without="Go on without Claude")   # which reviewer: --reviewer, never guessed from words
        self.assertIn("--reviewer", str(e.exception))
        v, text = self.reviewed(without="Go on without Claude", reviewer=["claude"])
        [rec] = self.task["reviews"]
        self.assertEqual(rec["verdict"], "clear")
        self.assertIn("one was skipped on the person's word, with no verdict", text, "never a plain nothing to fix")
        self.assertIn("Claude Code was skipped on the person's word and hasn't judged the change since", text)
        self.assertEqual([(x["agent"], x["outcome"]) for x in rec["slots"]], [("codex", "passed"), ("claude", "waived")])
        self.assertEqual(rec["slots"][1]["waived"], "Go on without Claude")
        self.assertEqual(len(self.starts()), 2)
        from shepherdr_task import review_slots, review_without
        self.assertEqual(review_slots.note(self.task), f"Reviewers (round 1, commit {a[:7]}): Codex passed; Claude Code "
                                                        "stopped with an error (maybe refused by its provider), then skipped "
                                                        "on your word. Skipped on the person's word: “Go on without Claude”. "
                                                        "Claude Code hasn't judged the change since it was skipped, so its "
                                                        "merge waits for the person.")
        self.assertEqual(rec["waived"], ["claude"])
        # review round 1's blocker: a skipped reviewer is no pass of its own: the merge waits for the person
        from shepherdr_task import review_risk
        self.assertEqual(review_risk.hold_words(rec), review_risk.WAIVED + ".")
        self.assertEqual(review_risk.policy(self.store, self.task, "checks"), "ask")
        # and a later round never starts it again on its own: it stays skipped, with the person's words
        b = self.commit("the next fix")
        v, text = self.reviewed(answer="nothing to answer")
        self.assertEqual(len(self.starts()), 3, "only Codex started")
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["running", "waived"])
        self.answer(self.rows()[1], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        self.assertEqual(([x["outcome"] for x in self.task["reviews"][-1]["slots"]], self.task["reviews"][-1]["head"]),
                         (["passed", "waived"], b))
        # review round 2's blocker: a later round the others passed never vouches for what the skipped one missed
        self.task["head"] = b
        self.assertEqual(review_risk.policy(self.store, self.task, "checks"), "ask")
        self.assertIn("(Claude Code)", self.task["risk_held"]["why"])

    def test_a_skipped_reviewer_reads_all_it_missed_and_then_lifts_the_hold(self):
        """Review round 2's blocker: Claude Code skipped in round 1, then started again on the person's word in a later
        round, reads on from the last commit it judged itself (here none: the whole change), never only round 2's
        diff; once it judged it, the hold for it lifts."""
        from shepherdr_task import review_risk
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], None, end="error")
        self.reviewed()
        self.hc.terms[r[2]["address"]]["state"] = "finished"
        self.reviewed(without="Go on without Claude", reviewer=["claude"])
        b = self.commit("the next fix")
        self.reviewed(go_ahead="Claude can review again", reviewer=["claude"], answer="nothing")
        r = self.rows()
        self.assertEqual((r[1]["sha"], r[2]["sha"]), (b, b))
        with open(r[2]["prompt"]) as f:
            claude = f.read()
        with open(r[1]["prompt"]) as f:
            codex = f.read()
        self.assertNotIn("The last recorded round", claude, "it never judged round 1: it reads the whole change")
        self.assertIn("against main", claude)
        self.assertIn("The last recorded round, round 1", codex, "Codex judged round 1: it reads on from there")
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        rec = self.task["reviews"][-1]
        self.assertEqual([x["outcome"] for x in rec["slots"]], ["passed", "passed"])
        self.assertIn("the whole change", rec["slots"][1]["covered"])
        self.assertIn(f"what changed since {a[:7]}", rec["slots"][0]["covered"])
        self.task["head"] = b
        self.assertEqual(review_risk.policy(self.store, self.task, "checks"), "checks", "it judged all it had missed")

    def test_the_go_ahead_starts_only_the_refused_reviewer(self):
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: must fix")
        self.answer(r[2], None, end="error")
        self.reviewed()
        with self.assertRaises(Exception):
            self.reviewed(go_ahead="")   # only with the person's own words
        self.hc.terms[r[2]["address"]]["state"] = "finished"   # ended (an errored one is left live, as with one reviewer)
        self.reviewed(go_ahead="Yes, try Claude again", reviewer=["claude"])
        self.assertEqual(len(self.starts()), 3)
        self.assertEqual(self.starts()[-1][self.starts()[-1].index("--name") + 1], "shep-1-review-2")
        self.assertEqual(self.rows()[2]["go_ahead"], "Yes, try Claude again")
        self.assertEqual(self.task["review_round"]["slots"][0]["state"], "must_fix", "the other result kept")

    def test_a_crash_after_the_first_launch_never_passes(self):
        a = self.two()
        real = self.hc.run

        def run(argv, **kw):
            if argv[:3] == ["hc", "run", "--bg"] and argv[argv.index("--name") + 1] == "shep-1-review-2":
                self.hc.calls.append(list(argv))
                return types.SimpleNamespace(returncode=1, stdout="", stderr="hc: server went away")
            return real(argv, **kw)
        saved = []
        self.store.save = lambda: saved.append(json.loads(json.dumps(self.task.get("review_round"))))
        with mock.patch.object(review_records, "run", run):
            v, text = self.reviewed()
        self.assertEqual([x.get("state") for x in saved[0]["slots"]], ["waiting", "waiting"],
                         "every slot on disk, waiting, before any reviewer starts")
        self.assertIn("Codex still reviewing; Claude Code ended without a verdict", text)
        slots = self.task["review_round"]["slots"]
        self.assertEqual((slots[0]["state"], slots[1]["state"]), ("running", "failed"))
        self.assertIn("didn't start", slots[1]["why"])
        self.answer(self.rows()[1], "Risky change: no\nVerdict: nothing to fix")
        self.task["head"] = a
        self.assertIsNotNone(review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False))
        self.assertFalse(review_records.passed_for(self.store, self.task, self.wt, a, lambda *x: False))
        v, text = self.reviewed()   # Codex's result kept; Claude Code is the person's, never started again on its own
        self.assertNotIn("reviews", self.task)
        self.assertEqual(len(self.starts()), 2)
        self.assertIn("Codex passed; Claude Code ended without a verdict", text)
        self.assertIn("is the person's", text)
        self.reviewed(go_ahead="Start Claude again", reviewer=["claude"])
        self.assertEqual((len(self.starts()), self.rows()[2]["sha"]), (3, a), "only on the person's word")

    def test_a_restart_mid_round_keeps_both_reviewers_state(self):
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        # the task list saved and read back (a restart of Herdr, or of the worker)
        self.store.data["tasks"][0] = json.loads(json.dumps(self.task))
        self.task = self.store.data["tasks"][0]
        words = review_records.still_running_words(self.store, self.task)
        self.assertIn("shep-1-review-2 is still at work on review round 1", words)
        self.assertNotIn("shep-1-review is still", words, "the finished one's result is kept, not waited for")
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["passed", "running"])
        self.answer(self.rows()[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        [rec] = self.task["reviews"]
        self.assertEqual(([x["outcome"] for x in rec["slots"]], rec["head"]), (["passed", "passed"], a))

    def test_a_restart_after_a_reviewer_errored_keeps_it_refused(self):
        self.two()
        self.reviewed()
        r = self.rows()
        self.hc.terms[r[2]["address"]].update(state="finished", status={"state": "error"})
        words = review_records.still_running_words(self.store, self.task)
        self.assertIn("shep-1-review-2 on review round 1", words)
        self.assertIn("doesn't start it again on its own", words)
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        v, text = self.reviewed()
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["passed", "refused"])
        self.assertEqual(len(self.starts()), 2)

    def test_a_reviewer_whose_cli_is_missing_never_passes(self):
        self.commit("fixed")
        self.task["review_reviewers"] = [{"agent": "codex", "command": "codex -m a"},
                                         {"agent": "claude", "why": "Claude Code can't review because it isn't installed here."}]
        v, text = self.reviewed()
        self.assertEqual(len(self.starts()), 1)
        self.assertIn("Claude Code couldn't run here", text)
        self.answer(self.rows()[1], "Risky change: no\nVerdict: nothing to fix")
        v, text = self.reviewed()
        self.assertNotIn("reviews", self.task, "a missing reviewer is no pass")
        self.assertIn("isn't installed here", text)
        self.assertIn("--without", text)
        self.assertEqual(len(self.starts()), 1, "never looked up again and started on its own")
        # review round 2: the person's go-ahead checks it again, live: still missing, nothing starts
        self.live["claude"] = (None, "Claude Code can't review because it isn't signed in here.", None)
        with self.assertRaises(Exception) as e:
            self.reviewed(go_ahead="Try Claude now", reviewer=["claude"])
        self.assertIn("still can't review here: Claude Code can't review because it isn't signed in here.", str(e.exception))
        self.assertEqual(len(self.starts()), 1)
        self.live["claude"] = ("claude -m c", None, "c")   # signed in now, its Reviewer line on another model
        self.reviewed(go_ahead="Try Claude now", reviewer=["claude"])
        self.assertEqual(len(self.starts()), 2, "signed in now: it starts, on their word")

    # ---- review round 1's findings (each failed before its fix) ----------------------------------------------------

    def both_refused(self):
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], None, end="error")
        self.answer(r[2], None, end="error")
        self.reviewed()
        for x in r.values():
            self.hc.terms[x["address"]]["state"] = "finished"
        return a

    def test_a_go_ahead_starts_only_the_reviewer_it_names(self):
        self.both_refused()
        with self.assertRaises(Exception) as e:
            self.reviewed(go_ahead="Try again")
        self.assertIn("--reviewer <cli>", str(e.exception))
        with self.assertRaises(Exception) as e:
            self.reviewed(go_ahead="Retry Codex, leave Claude alone")   # words alone never pick: review round 2
        self.assertIn("--reviewer", str(e.exception))
        with self.assertRaises(Exception) as e:
            self.reviewed(go_ahead="Try Codex again", reviewer=["claude"])   # words naming only the other one
        self.assertIn("The person's words name Codex, and --reviewer is Claude Code", str(e.exception))
        # review round 3's blocker: one word, one reviewer: never both picked at once, never words naming the other
        for words, picked in (("Try Codex again, leave Claude alone", ["codex", "claude"]),
                              ("Try both again", ["codex", "claude"]),
                              ("Try Codex again, leave Claude alone", ["claude"]),
                              ("Try Codex again, leave Claude alone", ["codex"])):
            with self.assertRaises(Exception) as e:
                self.reviewed(go_ahead=words, reviewer=picked)
            self.assertIn("Nothing was changed", str(e.exception))
            with self.assertRaises(Exception):
                self.reviewed(without=words, reviewer=picked)
        self.assertEqual(len(self.starts()), 2, "nothing started on a word that doesn't say which")
        self.assertNotIn("reviews", self.task, "nothing skipped either")
        self.reviewed(go_ahead="Retry Codex", reviewer=["codex"])
        self.assertEqual(len(self.starts()), 3)
        self.assertEqual(self.rows()[1]["go_ahead"], "Retry Codex")
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["running", "refused"])
        # "Try both again": the same words, one command for each, each kept on its own reviewer
        self.reviewed(go_ahead="Try both again", reviewer=["claude"])
        self.assertEqual((len(self.starts()), self.rows()[2]["go_ahead"]), (4, "Try both again"))

    def test_a_go_ahead_with_one_waiting_still_names_it(self):
        """Review round 2's blocker: with only Claude Code refused, "Try Codex again" never starts Claude Code."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: must fix")
        self.answer(r[2], None, end="error")
        self.reviewed()
        self.hc.terms[r[2]["address"]]["state"] = "finished"
        with self.assertRaises(Exception) as e:
            self.reviewed(go_ahead="Try Codex again")
        self.assertIn("--reviewer", str(e.exception))
        with self.assertRaises(Exception) as e:
            self.reviewed(go_ahead="Try Codex again", reviewer=["codex"])
        self.assertIn("Codex isn't waiting for the person", str(e.exception))
        with self.assertRaises(Exception) as e:
            self.reviewed(go_ahead="Try Codex again", reviewer=["claude"])
        self.assertIn("name Codex, and --reviewer is Claude Code", str(e.exception))
        self.assertEqual(len(self.starts()), 2)
        with self.assertRaises(Exception) as e:
            self.reviewed(reviewer=["claude"])   # --reviewer goes with the person's word
        self.assertIn("give it with one of them", str(e.exception))
        self.reviewed(go_ahead="Yes, try it again", reviewer=["Claude Code"])
        self.assertEqual((len(self.starts()), self.rows()[2]["go_ahead"]), (3, "Yes, try it again"))

    def test_a_refusal_outlives_its_round(self):
        """A round decided without a refused reviewer never lets the next round start it on its own."""
        self.both_refused()
        self.reviewed(without="Go on without Claude", reviewer=["claude"])
        self.reviewed(go_ahead="Try Codex again", reviewer=["codex"])
        self.answer(self.rows()[1], "Risky change: no\nVerdict: must fix")
        self.reviewed()
        self.assertEqual([x["outcome"] for x in self.task["reviews"][-1]["slots"]], ["must_fix", "waived"])
        self.commit("the fix")
        self.reviewed(answer="fixed")
        self.assertEqual(len(self.starts()), 4, "the next round starts Codex alone")
        # both skipped on the person's word: nothing to start, and reviewed says so
        self.task["review_held"]["codex"] = {"state": "refused", "at": self.task["review_held"]["claude"]["at"],
                                             "waived": "Go on without both"}
        self.task.pop("review_round")
        self.rows()[1]["state"] = "recorded"
        self.commit("more")
        with self.assertRaises(Exception) as e:
            self.reviewed(answer="more")
        self.assertIn("go on without every one of its reviewers", str(e.exception))
        self.assertEqual(len(self.starts()), 4)

    def test_waiving_every_reviewer_says_each_ones_own_outcome(self):
        self.two()
        self.task["review_reviewers"][1] = {"agent": "claude", "why": "Claude Code can't review because it isn't installed here."}
        # an earlier round of this run found it risky: the hand-in without review says so
        self.task["reviews"] = [{"round": 1, "result": "report", "launch": "rv-0", "head": "0" * 40, "verdict": "must_fix",
                                 "at": 1, "risk": {"risky": True, "why": "it touches sign-in"}}]
        self.task["started"] = 0
        a = self.commit("fixed again")
        self.reviewed(answer="fixed")
        self.answer(self.rows()[1], None, end="error")
        self.reviewed()
        self.hc.terms[self.rows()[1]["address"]]["state"] = "finished"
        self.reviewed(without="Hand it in without them", reviewer=["codex"])
        self.assertNotIn("review_without", self.task, "Claude Code is still the person's to decide")
        self.reviewed(without="Hand it in without them", reviewer=["claude"])
        from shepherdr_task import review_without
        line = review_without.note(self.task)
        self.assertIn(f"none of its reviewers gave its findings on commit {a[:7]}", line)
        self.assertIn("Codex stopped with an error (maybe refused by its provider), then skipped on your word", line)
        self.assertIn("Claude Code couldn't run here, then skipped on your word", line)
        self.assertIn("An earlier round said it is risky: it touches sign-in.", line)
        self.assertNotIn("its Claude Code reviewer ended in an error", line)

    def test_a_round_after_a_hand_in_without_review_replaces_its_line(self):
        """Review round 2: both skipped, then the person had both review after all: the hand-in says what they found,
        never both "No review ran" and "both passed"."""
        from shepherdr_task import review_without
        self.both_refused()
        self.reviewed(without="Hand it in", reviewer=["codex"])
        self.reviewed(without="Hand it in", reviewer=["claude"])
        old = review_without.with_note("- did it", self.task)
        self.assertIn("No review ran", old)
        self.task["details"] = old   # handed in, then back at work
        self.reviewed(go_ahead="Review it after all", reviewer=["codex"])
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["running", "waived"])
        self.reviewed(go_ahead="Review it after all", reviewer=["claude"])   # skipped, started again on their word
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["running", "running"])
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        self.assertNotIn("review_without", self.task)
        new = review_without.with_note(old, self.task)   # a hand-in again, its old details given back
        self.assertNotIn("No review ran", new)
        self.assertIn("Codex passed; Claude Code passed.", new)
        self.assertEqual(new.count("Reviewers (round"), 1)
        # review round 3: the card's own details (shown as kept) were brought up to date by reviewed itself
        self.assertNotIn("No review ran", self.task["details"])
        self.assertIn("Codex passed; Claude Code passed.", self.task["details"])
        self.assertIn("- did it", self.task["details"])

    def test_an_open_round_is_on_the_hand_in(self):
        """Review round 2: a refusal in a round still open is in the card's line, not the older round's pass."""
        from shepherdr_task import review_slots
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        from shepherdr_task import review_without
        self.task["details"] = review_without.with_note("- did it", self.task)   # ready once, then back at work
        self.assertIn("Codex passed; Claude Code passed.", self.task["details"])
        b = self.commit("more")
        self.reviewed(answer="more")
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], None, end="error")
        self.reviewed()
        line = (f"Reviewers (round 2, commit {b[:7]}, not finished): Codex passed; Claude Code stopped with an "
                "error (maybe refused by its provider).")
        self.assertEqual(review_slots.note(self.task), line)
        self.assertNotEqual(a, b)
        # review round 3: the card shows the details as kept: reviewed keeps them current, never the older pass
        self.assertEqual(self.task["details"], f"- did it\n- {line}")

    def test_a_skip_while_the_other_still_runs_waits_for_it(self):
        self.both_refused()
        self.reviewed(go_ahead="Try it again", reviewer=["codex"])
        v, text = self.reviewed(without="Go on without it", reviewer=["claude"])
        self.assertNotIn("review_without", self.task, "never a hand-in without review while Codex reads it")
        self.assertNotIn("reviews", self.task)
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["running", "waived"])
        self.answer(self.rows()[1], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        self.assertEqual([x["outcome"] for x in self.task["reviews"][-1]["slots"]], ["passed", "waived"])

    def test_one_reviewer_keeps_its_details_as_they_are(self):
        self.commit("fixed")
        self.task["details"] = "- did it"
        self.reviewed()
        self.assertEqual(self.task["details"], "- did it")

    def test_a_waived_round_is_no_pass_but_ready_takes_it_by_the_persons_word(self):
        """Review round 3: a round decided without a skipped reviewer is never a pass (passed_for, the Final check's
        gate); ready takes it only by the person's word (waived_on), and its merge waits for them."""
        from shepherdr_task import review_risk, review_slots
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], None, end="error")
        self.reviewed()
        self.hc.terms[r[2]["address"]]["state"] = "finished"
        self.reviewed(without="Go on without Claude", reviewer=["claude"])
        self.task["head"] = a
        self.assertFalse(review_records.passed_for(self.store, self.task, self.wt, a, lambda *x: False))
        self.assertTrue(review_slots.waived_on(self.store, self.task, self.wt, a, lambda *x: False))
        self.assertIsNone(review_records.refusal(self.store, self.task, self.wt, lambda *x: "a round is missing",
                                                 lambda *x: False), "ready takes it, on the person's word")
        self.assertEqual(review_risk.policy(self.store, self.task, "auto"), "ask", "and its merge waits for them")
        # a must-fix from the reviewer that judged it is never taken this way
        self.task["reviews"][-1]["verdict"] = "must_fix"
        self.assertFalse(review_slots.waived_on(self.store, self.task, self.wt, a, lambda *x: False))
        # nor a round on another commit
        b = self.commit("later")
        self.task["reviews"][-1]["verdict"] = "clear"
        self.assertFalse(review_slots.waived_on(self.store, self.task, self.wt, b, lambda *x: False))

    def test_a_crash_mid_start_of_a_reviewer_that_was_refused_keeps_it_refused(self):
        """Review round 3's blocker: `reviewed` died after starting Claude Code, before keeping its launch row; that
        reviewer then ended in an error (its log says so). Recovery reads it, and never starts it again on its own."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], None, end="error")
        lid = r[2]["id"]
        self.task["review_launches"].remove(r[2])
        self.task["review_round"]["slots"][1]["state"] = "starting"
        self.hc.terms[r[2]["address"]].update(state="finished")   # ended, still known to hc by its label
        v, text = self.reviewed()
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "refused")
        self.assertEqual(len(self.starts()), 2, "never started again on its own")
        self.assertIn("is the person's", text)
        # hc forgot it too: its own log (found by the launch id) still says it ended in an error
        self.task["review_launches"] = [x for x in self.task["review_launches"] if x.get("id") != lid]
        self.task["review_round"]["slots"][1].update(state="starting")
        self.task.pop("review_held", None)
        self.hc.terms.pop(r[2]["address"])
        with mock.patch("shepherdr_task.review_records.logs_of", lambda s, t, row, k: iter([r[2]["log"]])):
            v, text = self.reviewed()
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "refused")
        self.assertEqual(len(self.starts()), 2)

    def timing_out(self, *agents):
        """hc run that starts the reviewer, then never answers, for these CLIs."""
        real = self.hc.run

        def run(argv, **kw):
            got = real(argv, **kw)
            if argv[:3] == ["hc", "run", "--bg"] and argv[argv.index("--") + 1] in agents:
                raise subprocess.TimeoutExpired(argv, 30)
            return got
        return mock.patch.object(review_records, "run", run)

    def test_a_start_hc_never_confirmed_is_the_persons(self):
        """The Assistant's check: Claude Code's start timed out (it began, and its provider refused it). Its slot is the
        person's at once, "didn't confirm its start": never started again on its own, whatever hc says later."""
        a = self.two()
        with self.timing_out("claude"):
            v, text = self.reviewed()
        sl = self.task["review_round"]["slots"][1]
        self.assertEqual((sl["state"], len(self.starts())), ("failed", 2))
        self.assertIn("Claude Code didn't confirm its start", text)
        addr = next(x for x, k in self.hc.terms.items() if k["labels"].get("shepherdr.agent") == "claude")
        self.hc.terms[addr].update(state="finished", turn=1, status={"state": "error"})
        self.answer(self.rows()[1], "Risky change: no\nVerdict: nothing to fix")
        for _ in range(3):
            v, text = self.reviewed()
        self.assertEqual(len(self.starts()), 2, "never started again on its own")
        self.assertIn("is the person's", text)
        self.reviewed(go_ahead="Start Claude again", reviewer=["claude"])
        self.assertEqual((len(self.starts()), self.rows()[2]["sha"]), (3, a), "only on the person's word")

    def test_every_start_timing_out_keeps_the_round_and_starts_nothing_again(self):
        """Codex's case: every start timed out. The round is kept (they may have begun), both are the person's, and
        nothing starts again on its own."""
        self.two()
        with self.timing_out("codex", "claude"):
            v, text = self.reviewed()
        self.assertIn("review_round", self.task, "kept: they may have begun")
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["failed", "failed"])
        for _ in range(2):
            v, text = self.reviewed()
        self.assertEqual(len(self.starts()), 2)
        self.assertIn("are the person's", text)
        self.assertNotIn("reviews", self.task)

    def test_a_recovered_errored_reviewer_with_a_failed_get_and_no_log_is_never_restarted(self):
        """Codex's case: a crash mid-start; `hc ls` finds the reviewer (ended in an error), then `hc get` fails and it
        has no log. A failed get is unknown: while the label lookup answers, it is read as refused; while that fails
        too, it waits. Never started again on its own."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.task["review_launches"].remove(r[2])
        self.task["review_round"]["slots"][1]["state"] = "starting"
        self.hc.terms[r[2]["address"]].update(state="finished", turn=1, status={"state": "error"})
        real = self.hc.get
        ls_up = {"on": False}

        def get(*args):
            if args[:1] == ("get",) and args[1] == r[2]["address"]:
                return None   # hc get fails
            if args[:2] == ("ls", "--label") and not ls_up["on"] and self.task["review_round"]["slots"][1]["state"] != "starting":
                return None   # after it was found, the lookup fails too for a while
            return real(*args)
        with mock.patch.object(review_records, "hc_json", get), \
                mock.patch("shepherdr_task.review_records.logs_of", lambda *a: iter([])):
            self.reviewed()
            self.assertEqual(self.task["review_round"]["slots"][1]["state"], "running", "found by ls: unknown, waits")
            self.assertEqual(len(self.starts()), 2)
            ls_up["on"] = True
            v, text = self.reviewed()
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "refused")
        self.assertEqual(len(self.starts()), 2, "never started again on its own")

    def test_a_recovered_errored_reviewer_whose_ls_status_is_a_word_is_refused_first(self):
        """The Assistant's last check: a crash mid-start, `hc get` fails, there is no log, and `hc ls` gives `status`
        as a bare word ("error"): collection never crashes on it, and the refusal is on the row before the log is read
        (so a failure there can't lose it). It is refused and never started again on its own."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.task["review_launches"].remove(r[2])
        self.task["review_round"]["slots"][1]["state"] = "starting"
        self.hc.terms[r[2]["address"]].update(state="finished", turn=1, status={"state": "error"})
        real = self.hc.get

        def get(*args):
            if args[:1] == ("get",) and args[1] == r[2]["address"]:
                return None   # hc get fails
            got = real(*args)
            if args[:2] == ("ls", "--label") and isinstance(got, dict):
                got = {**got, "terminals": [{**x, "status": "error"} for x in got.get("terminals") or []]}
            return got
        seen = []

        def logs(s, t, row, k):
            seen.append((row.get("state"), row.get("why")))
            raise OSError("its log can't be read")
        with mock.patch.object(review_records, "hc_json", get), \
                mock.patch("shepherdr_task.review_records.logs_of", lambda *a: iter([])):
            self.reviewed()   # found again by ls
            with mock.patch.object(review_records, "logs_of", logs), self.assertRaises(OSError):
                review_records.collect(self.store, self.task, next(x for x in self.task["review_launches"]
                                                                   if x.get("slot") == 2))
            self.assertEqual(seen, [("failed", "an error")], "the refusal is on the row before its log is read")
            v, text = self.reviewed()   # a bare-word status never crashes collection
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "refused")
        self.assertEqual(len(self.starts()), 2, "never started again on its own")

    def test_hc_refusing_a_start_still_fails_it(self):
        """hc said it didn't start (an error exit): that slot is failed, the person's."""
        self.two()
        real = self.hc.run

        def run(argv, **kw):
            if argv[:3] == ["hc", "run", "--bg"] and argv[argv.index("--") + 1] == "claude":
                self.hc.calls.append(list(argv))
                return types.SimpleNamespace(returncode=1, stdout="", stderr="no such session")
            return real(argv, **kw)
        with mock.patch.object(review_records, "run", run):
            self.reviewed()
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "failed")

    def test_a_first_review_puts_each_outcome_on_the_card(self):
        """The final check's finding: a task with no details yet (never handed in) shows each reviewer's outcome on
        its card as soon as reviewed records it."""
        a = self.two()
        self.assertNotIn("details", self.task)
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], None, end="error")
        self.reviewed()
        self.assertEqual(self.task["details"], f"- Reviewers (round 1, commit {a[:7]}, not finished): Codex passed; "
                                               "Claude Code stopped with an error (maybe refused by its provider).")

    def test_a_retry_records_the_model_that_ran(self):
        """Review round 3: Settings' Reviewer line moved to another model before the person's go-ahead: the slot
        records the model of the command that ran."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], None, end="error")
        self.reviewed()
        self.hc.terms[r[2]["address"]]["state"] = "finished"
        self.live["claude"] = ("claude -m c", None, "c")
        self.reviewed(go_ahead="Try it again", reviewer=["claude"])
        self.assertEqual(self.starts()[-1][self.starts()[-1].index("--") + 1:][:3], ["claude", "-m", "c"])
        self.answer(self.rows()[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        self.assertEqual(self.task["reviews"][-1]["slots"][1]["model"], "c")

    def test_a_missing_verdict_is_the_persons_at_once(self):
        """The Assistant's check: no automatic retry at all. A reviewer with no Verdict line is ended (at rest) and
        waits for the person; their word starts it again on the round's commit."""
        a = self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], "Looks fine to me.")   # no Verdict line, its reviewer still live at rest
        v, text = self.reviewed()
        self.assertEqual(self.hc.terms[r[2]["address"]]["state"], "finished", "ended at rest")
        self.assertEqual(len(self.starts()), 2, "never started again on its own")
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "failed")
        self.assertIn("Claude Code (it gave no Verdict line) is the person's", text)
        self.reviewed(go_ahead="Run Claude again", reviewer=["claude"])
        self.assertEqual((len(self.starts()), self.rows()[2]["sha"]), (3, a))

    def test_a_reviewer_someone_talks_to_is_left_and_waits_for_the_person(self):
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], "Looks fine to me.")
        with mock.patch.object(review_records, "end", lambda row, k: "left"):   # someone talks to it: left running
            v, text = self.reviewed()
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "failed")
        self.assertIn("left running on a later turn", text)
        self.assertEqual(len(self.starts()), 2, "nothing started on its own")

    def test_a_failure_saved_before_its_reviewer_ended_never_starts_on_recovery(self):
        """Review round 2's case under the Assistant's check: `reviewed` died after saving the failed result: the next
        one starts nothing on its own; the slot waits for the person."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], "Looks fine to me.")   # no Verdict line
        sl = self.task["review_round"]["slots"][1]
        r[2]["state"] = "recorded"
        sl.update(state="failed", why="it gave no Verdict line")
        v, text = self.reviewed()
        self.assertEqual((sl["state"], len(self.starts())), ("failed", 2))
        self.assertIn("is the person's", text)

    def test_a_crash_between_two_starts_starts_the_other_on_recovery(self):
        """Review round 2: `reviewed` died after starting Codex, before Claude Code: its slot is on disk, waiting, and
        the next reviewed starts it (Codex's reviewer found again, never started twice)."""
        a = self.two()
        real = review_records.start
        calls = []

        def start(*x, **kw):
            calls.append(kw.get("slot"))
            if kw.get("slot") == 2 and len(calls) == 2:
                raise KeyboardInterrupt   # the process dies mid-start
            return real(*x, **kw)
        saved = []
        self.store.save = lambda: saved.append(json.loads(json.dumps(self.task)))
        with mock.patch.object(review_records, "start", start), self.assertRaises(KeyboardInterrupt):
            self.reviewed()
        # what is on disk: Codex starting (its launch id saved, its row not), Claude Code waiting
        disk = next(x for x in reversed(saved) if [s.get("state") for s in x["review_round"]["slots"]] == ["running", "waiting"]
                    or [s.get("state") for s in x["review_round"]["slots"]] == ["starting", "waiting"])
        self.task.clear()
        self.task.update(disk)
        self.task["review_round"]["slots"][1]["state"] = "waiting"
        v, text = self.reviewed()
        self.assertEqual([x["state"] for x in self.task["review_round"]["slots"]], ["running", "running"])
        self.assertEqual(len(self.starts()), 2, "Codex once, Claude Code once")
        self.assertEqual(self.rows()[2]["sha"], a)
        self.assertNotIn("None", text)

    def test_a_crash_mid_start_is_found_again_by_its_launch_id(self):
        """The round and each slot's launch id are saved before its hc run; a `reviewed` that died after starting the
        reviewer but before keeping its launch row finds it by its label and reads it on."""
        a = self.two()
        saved = []
        self.store.save = lambda: saved.append(json.loads(json.dumps(self.task.get("review_round"))))
        self.reviewed()
        self.assertTrue(any(r and [x.get("state") for x in r["slots"]] == ["running", "starting"] for r in saved),
                        "the second slot was on disk as starting, with its launch id, before its start")
        # as if it died there: its launch row never kept, its reviewer running under its launch id
        r = self.rows()
        lid = r[2]["id"]
        self.task["review_launches"].remove(r[2])
        self.task["review_round"]["slots"][1]["state"] = "starting"
        k = self.hc.terms[r[2]["address"]]
        k["labels"] = {"shepherdr.review": lid}
        with mock.patch("shepherdr_task.review_slots.hc_json",
                        lambda *x: {"terminals": [k]} if x[:3] == ("ls", "--label", f"shepherdr.review={lid}") else None):
            self.reviewed()
        again = self.rows()[2]
        self.assertEqual((again["id"], again["address"], again["sha"]), (lid, k["address"], a))
        self.assertEqual(len(self.starts()), 2, "adopted, never started twice")
        self.answer(self.rows()[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(again, "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        self.assertEqual([x["outcome"] for x in self.task["reviews"][-1]["slots"]], ["passed", "passed"])

    def test_a_crash_mid_start_with_nothing_found_is_the_persons(self):
        """The Assistant's check: a start herdr-core and the logs know nothing of didn't confirm: the person's, never
        started again on its own."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.task["review_launches"].remove(r[2])
        self.hc.terms[r[2]["address"]]["state"] = "finished"
        self.task["review_round"]["slots"][1]["state"] = "starting"
        with mock.patch("shepherdr_task.review_slots.hc_json", lambda *x: {"terminals": []}):
            v, text = self.reviewed()
        self.assertEqual(len(self.starts()), 2)
        self.assertEqual(self.task["review_round"]["slots"][1]["state"], "failed")
        self.assertIn("Claude Code didn't confirm its start", text)
        self.assertIn("is the person's", text)

    def test_each_slot_keeps_its_model_and_whole_findings(self):
        self.two()
        self.task["review_reviewers"][1]["model"] = "opus"
        self.task["review_reviewers"][0].pop("model", None)
        self.reviewed()
        r = self.rows()
        # review round 2: a blocker in the middle of a 12 KB answer, where one reviewer's record keeps head and tail
        long = ("1. major: " + "first " * 1000 + "\n2. blocker: the second reviewer's blocker.\n" + "then " * 1000
                + "\nRisky change: no\nVerdict: must fix")
        self.assertGreater(len(long), 10000)
        self.answer(r[1], "1. major: " + "x " * 3000 + "\nRisky change: no\nVerdict: must fix")
        self.answer(r[2], long)
        self.reviewed()
        rec = self.task["reviews"][-1]
        self.assertEqual(rec["slots"][1]["model"], "opus")
        self.assertEqual(rec["slots"][0]["model"], "default", "its CLI's own default, said so")
        self.assertIn("the second reviewer's blocker", rec["slots"][1]["findings"])
        self.assertIn("the second reviewer's blocker", rec["text"], "never cut a second time")
        self.assertNotIn("cut", rec["slots"][1])

    def test_a_reviewer_settings_says_cant_start_is_missing(self):
        from shepherdr_task import review_slots
        lines = [{"label": "Reviewer", "value": {"agent": "codex", "command": "codex -m a"}, "cant_start": True,
                  "notice": "Codex isn't installed here."},
                 {"label": "Reviewer 2", "value": {"agent": "claude", "command": "claude -m b"}}]
        self.assertEqual(review_slots.from_lines(["codex", "claude"], lines),
                         [{"agent": "codex", "why": "Codex isn't installed here."},
                          {"agent": "claude", "command": "claude -m b", "model": "default"}])
        # the brief's live check moves the slots with it
        self.task["review_reviewers"] = [{"agent": "codex", "command": "codex -m a"}, {"agent": "claude", "command": "x"}]
        review_slots.restamp(self.task, lines)
        self.assertEqual(self.task["review_reviewers"][0], {"agent": "codex", "why": "Codex isn't installed here."})

    def test_a_round_of_several_counts_once(self):
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Risky change: no\nVerdict: must fix")
        self.answer(r[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        b = self.commit("the fix")
        v, text = self.reviewed(answer="Fixed the retry.")
        self.assertIn("round 2 of 2", text)
        r = self.rows()
        self.assertEqual((r[1]["sha"], r[2]["sha"]), (b, b))
        with open(r[2]["prompt"]) as f:
            prompt = f.read()
        self.assertIn("The last recorded round, round 1", prompt, "a later round reads only what changed since")
        self.answer(r[1], "Risky change: no\nVerdict: nothing to fix")
        self.answer(r[2], "Risky change: no\nVerdict: nothing to fix")
        self.reviewed()
        self.assertEqual([x["round"] for x in self.task["reviews"]], [1, 2])
        self.assertEqual(commands.rounds_used(self.task), 2)


class ToldAsRecorded(unittest.TestCase):
    """dmalis/shepherdr#775: a review's result reaches the person as Shepherdr recorded it. A failed slot and a missing
    one are never told as passed or as "no findings" (review_slots.recorded, ask_words, told_wrong); an empty end
    records how it ended; only the person's own Try again starts a reviewer that waits for them."""

    git, commit, reviewed = ReviewedStartsAndRecords.git, ReviewedStartsAndRecords.commit, ReviewedStartsAndRecords.reviewed
    setUp = EachReviewerOnItsOwn.setUp
    two, rows, answer, starts = EachReviewerOnItsOwn.two, EachReviewerOnItsOwn.rows, EachReviewerOnItsOwn.answer, \
        EachReviewerOnItsOwn.starts

    def failed_and_missing(self):
        """The e2e run: Codex can't run here (its brief's live check found no command), Claude Code ends with no
        words."""
        self.live["codex"] = (None, "Codex isn't installed here.", None)
        self.commit("fixed")
        self.task["review_reviewers"] = [{"agent": "codex", "command": None, "why": "Codex isn't installed here."},
                                         {"agent": "claude", "command": "claude -m b"}]
        self.reviewed()
        claude = self.rows()[2]
        # herdr-core's own record of an ended terminal (hc get --json): its start and end, its exit code
        self.hc.terms[claude["address"]].update(state="finished", exit_code=0, created_ms=claude["at"] - 500,
                                                finished_ms=claude["at"] + 40_500)
        with mock.patch("shepherdr_task.reviewers.screen_text", lambda a: self.screen):
            v, text = self.reviewed()
        return claude, text

    screen = ""   # what `hc read` shows of its ended terminal

    def states(self):
        return [(x["agent"], x["state"]) for x in self.task["review_round"]["slots"]]

    def test_a_failed_and_a_missing_reviewer_are_never_told_as_passed(self):
        from shepherdr_task import review_slots
        _, text = self.failed_and_missing()
        self.assertEqual(self.states(), [("codex", "missing"), ("claude", "failed")])
        told = review_slots.recorded(self.task)
        asked = review_slots.ask_words(self.task)
        for words in (told, asked, text):
            self.assertNotRegex(words.casefold(), r"\bpass(ed)?\b|no findings", words)
        self.assertIn("Codex couldn't run here", told)
        self.assertIn("Claude Code ended without a verdict", told)
        self.assertIn("No reviewer gave a verdict, so it wasn't reviewed.", asked)
        self.assertTrue(review_slots.none_judged(self.task))
        # the e2e run's words: refused, with the record quoted; true words go through
        wrong = review_slots.told_wrong(self.task, "Fix the login", ["Claude Code's review ended with no findings."])
        self.assertIn("Claude Code passed or found nothing", wrong)
        self.assertIn(told, wrong)
        self.assertTrue(review_slots.told_wrong(self.task, "Fix the login", ["The review passed it with no findings."]))
        self.assertIsNone(review_slots.told_wrong(
            self.task, "Fix the login", ["Claude Code ended without a verdict and Codex couldn't run, so it wasn't "
                                         "reviewed. Claude didn't pass."], ["Hold it for a review", "Merge unreviewed"]))

    def test_a_name_before_a_colon_and_a_verdict_choice_are_caught(self):
        """The review's misses: "Claude Code: passed with no findings" lost its name at the colon, and "Land on
        Claude's verdict" named no review word."""
        from shepherdr_task import review_slots
        self.failed_and_missing()
        self.assertEqual(review_slots.false_claims(self.task, "Claude Code: passed with no findings."), ["claude"])
        self.assertEqual(review_slots.false_claims(self.task, "Review: Claude passed."), ["claude"])
        self.assertEqual(review_slots.unpassed_choices(self.task, ["Land on Claude's verdict", "Merge on its findings"]),
                         [("Land on Claude's verdict", "claude"), ("Merge on its findings", "codex")])
        self.assertIsNone(review_slots.told_wrong(self.task, "Fix the login", ["Claude Code: ended without a verdict."],
                                                  ["Try Claude's verdict again", "Merge unreviewed"]))

    def test_no_merge_choice_names_a_review_that_didnt_pass(self):
        from shepherdr_task import review_slots
        self.failed_and_missing()
        wrong = review_slots.told_wrong(self.task, "Fix the login", ["Merge it?"],
                                        ["Land on Claude's review", "Hold it"])
        self.assertIn("“Land on Claude's review” names a review that didn't pass", wrong)
        self.assertEqual(review_slots.unpassed_choices(self.task, ["Land on Claude's review", "Merge on the review",
                                                                   "Try Claude's review again", "Merge unreviewed"]),
                         [("Land on Claude's review", "claude"), ("Merge on the review", "codex")])
        # a review that passed may be named
        rnd = self.task["review_round"]
        rnd["slots"][1].update(state="passed")
        self.assertEqual(review_slots.unpassed_choices(self.task, ["Land on Claude's review"]), [])

    def test_an_empty_end_records_how_it_ended_and_shows_it(self):
        from shepherdr_task import review_slots
        claude, _ = self.failed_and_missing()
        slot = self.task["review_round"]["slots"][1]
        self.assertEqual(slot["exit"]["status"], "its terminal had ended (exit code 0)")
        self.assertIsInstance(slot["exit"]["ran_s"], int)
        self.assertEqual(self.rows()[2]["exit"], slot["exit"], "kept on its launch too")
        told = review_slots.recorded(self.task)
        self.assertRegex(told, r"Claude Code ended without a verdict \(.*ran \d+ s; Herdr says its terminal had ended "
                               r"\(exit code 0\)\)")

    def test_an_ended_terminal_is_recorded_from_its_own_end_its_screen_or_its_log(self):
        """The review found the proof's exit line (ran 41 s, exit code 0, its last words) was one the recorder couldn't
        produce: it read the screen only while live, had no log fallback, and timed it to when Herdr read it."""
        self.screen = "Claude Code v3\n\n  Error: 429  rate limited\n> "
        with mock.patch.object(review_records, "now", lambda: 10 ** 13):   # read long after it ended
            self.failed_and_missing()
        slot = self.task["review_round"]["slots"][1]
        self.assertEqual(slot["exit"], {"ran_s": 41, "status": "its terminal had ended (exit code 0)",
                                        "tail": "Claude Code v3 / Error: 429 rate limited"})
        # no screen to read: its log's last words (Claude Code's API error, Codex's turn error)
        log = write(os.path.join(self.root, "c.jsonl"), [
            {"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "Reading the diff."}]}},
            {"type": "assistant", "isApiErrorMessage": True,
             "message": {"id": "m2", "content": [{"type": "text", "text": "API Error: 429 rate_limit_error"}]}}])
        k = {"state": "finished", "exit_code": 1, "created_ms": 1000, "finished_ms": 4000}
        with mock.patch("shepherdr_task.reviewers.screen_text", lambda a: ""):
            self.assertEqual(review_records.exit_of({"address": "t5", "at": 900}, k, log),
                             {"ran_s": 3, "status": "its terminal had ended (exit code 1)",
                              "tail": "API Error: 429 rate_limit_error"})
            codex = write(os.path.join(self.root, "x.jsonl"), codex_rows("p", end="error"))
            self.assertEqual(review_records.exit_of({"address": "t5", "log": codex}, k)["tail"], "usage limit")
            # an ended terminal without herdr-core's end time: no length of run is made up
            self.assertNotIn("ran_s", review_records.exit_of({"address": "t5", "at": 900}, {"state": "finished"}))

    def retry(self, **more):
        return review_records.cmd_review_retry(argparse.Namespace(id="SHEP-1", json=False, folder=None, **more))

    def worker_told(self):
        """The task's worker in t1, and what it was sent (delivery faked; hc is refused under test)."""
        from shepherdr_task import answer_first, news
        sent = []
        for obj, name, value in ((commands, "workers", lambda s, t: [{"address": "t1"}]),
                                 (answer_first, "hold_behind", lambda s, t, a, text: False),
                                 (news, "send_or_hold", lambda a, text, *x, **k: sent.append((a, text)) or "sent")):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        return sent

    def test_the_persons_try_again_starts_only_that_reviewer(self):
        self.failed_and_missing()
        sent = self.worker_told()
        before = len(self.starts())
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HC_TERMINAL_ID", None)
            os.environ.pop("HC_TERMINAL_SOCKET", None)
            with self.assertRaises(Exception) as e:
                self.retry(reviewer=None)   # two reviewers: which one is never guessed
            self.assertIn("--reviewer", str(e.exception))
            self.assertEqual(len(self.starts()), before)
            self.retry(reviewer="claude")
        self.assertEqual(len(self.starts()), before + 1, "only Claude Code")
        again = self.rows()[2]
        self.assertEqual((again["agent"], again["state"], again["go_ahead"]),
                         ("claude", "running", review_records.RETRY_WORDS))
        [r] = self.task["review_retries"]
        self.assertEqual((r["by"], r["agent"], r["started"]), ("person", "claude", [again["name"]]))
        self.assertIn("again on your word; told t1.", self.said[-1][1])
        [(to, note)] = sent
        self.assertEqual(to, "t1")
        self.assertIn("The person tapped Try again on your reviewer's card: Herdr started Claude Code again", note)
        self.assertIn(f"wait-for {again['name']}", note)
        self.assertIn("reviewed SHEP-1", note)

    def refused_claude(self):
        """Codex passes; Claude Code's provider refuses it: its terminal stays open on the error."""
        self.two()
        self.reviewed()
        r = self.rows()
        self.answer(r[1], "Ask me first: none\nVerdict: nothing to fix")
        self.answer(r[2], "429 rate limited", end="error")
        self.reviewed()
        return r[2]

    def held_claude(self):
        rnd = review_slots.current(self.task)
        return (next(x for x in rnd["slots"] if x["agent"] == "claude") if rnd else
                review_slots.held(self.task)["claude"])

    def test_a_refused_reviewer_whose_terminal_is_open_is_tried_again(self):
        """The review found the tap refused while the refused reviewer's terminal was still open under its name: the
        person's Try again ends that terminal (at rest, Herdr's own for this task), then starts it."""
        old = self.refused_claude()
        self.assertEqual(self.held_claude()["state"], "refused")
        self.assertEqual(self.hc.terms[old["address"]]["state"], "live", "left open on its error")
        self.worker_told()
        self.assertTrue(review_records.retryable(self.task, "claude"))
        os.environ.pop("HC_TERMINAL_ID", None)
        self.retry(reviewer="claude")
        self.assertEqual(self.hc.terms[old["address"]]["state"], "finished", "its old terminal ended first")
        new = self.rows()[2]
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual((new["state"], new["go_ahead"]), ("running", review_records.RETRY_WORDS))

    def test_mid_turn_or_unable_to_start_the_refusal_is_kept(self):
        """A tap while its old terminal is mid-turn starts nothing; a replacement that can't start leaves the reviewer
        refused, its exit kept, never turned into "failed: it didn't start"."""
        old = self.refused_claude()
        self.held_claude()["exit"] = {"ran_s": 12, "tail": "429 rate limited"}
        self.worker_told()
        os.environ.pop("HC_TERMINAL_ID", None)
        before = len(self.starts())
        self.hc.terms[old["address"]]["status"] = {"state": "working"}
        with self.assertRaises(Exception) as e:
            self.retry(reviewer="claude")
        self.assertIn("still open and busy", str(e.exception))
        self.assertEqual(self.hc.terms[old["address"]]["state"], "live", "never cut mid-turn")
        self.assertEqual(len(self.starts()), before)
        self.hc.terms[old["address"]]["state"] = "finished"
        real = self.hc.run

        def refuse_runs(argv, **kw):
            if argv[:3] == ["hc", "run", "--bg"]:
                self.hc.calls.append(list(argv))
                return types.SimpleNamespace(returncode=1, stdout="", stderr="no such command")
            return real(argv, **kw)
        with mock.patch.object(review_records, "run", refuse_runs):
            with self.assertRaises(Exception) as e:
                self.retry(reviewer="claude")
        h = self.held_claude()
        self.assertEqual((h["state"], h["exit"]["tail"]), ("refused", "429 rate limited"), "kept as it was")
        self.assertTrue(review_records.retryable(self.task, "claude"), "still the person's to try again")
        self.assertNotIn("review_retries", self.task)

    def test_one_reviewer_that_ended_with_no_words_is_the_persons_to_try_again(self):
        """The review found one reviewer recorded "no words" got no card and its retry refused the go-ahead: the card
        and the command take the same rule (retryable)."""
        self.commit("fixed")
        self.task["review_reviewer"] = {"agent": "claude", "command": "claude -m b"}
        self.reviewed()
        row = self.task["review_launches"][-1]
        self.hc.terms[row["address"]].update(state="finished", exit_code=0)
        self.reviewed()
        last = self.task["review_launches"][-1]
        self.assertEqual(last["state"], "failed")
        self.assertNotIn(last["why"], ("an error", "unconfirmed"), "an empty end, no refusal")
        self.assertTrue(review_records.retryable(self.task))
        self.worker_told()
        os.environ.pop("HC_TERMINAL_ID", None)
        before = len(self.starts())
        self.retry(reviewer=None)
        self.assertEqual(len(self.starts()), before + 1)
        self.assertEqual(self.task["review_launches"][-1]["go_ahead"], review_records.RETRY_WORDS)
        self.assertFalse(review_records.retryable(self.task), "running now: nothing to try again")

    def test_an_agents_try_again_is_refused(self):
        self.failed_and_missing()
        sent = self.worker_told()
        before = len(self.starts())
        p = mock.patch("shepherdr_task.launch.caller_labels", lambda: {"shepherdr.role": "worker", "shepherdr.task": "f#1"})
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(os.environ.get("HC_TERMINAL_ID"), "t1", "the worker's terminal")
        with self.assertRaises(Exception) as e:
            self.retry(reviewer="claude")
        self.assertIn("Only the person retries a reviewer", str(e.exception))
        # the command line refuses it first, before --on or --detach could hide the terminal that asked
        from shepherdr_task import cli
        out = io.StringIO()
        for argv in (["review-retry", "SHEP-1", "--reviewer", "claude", "--json"],
                     ["--on", "mini", "review-retry", "SHEP-1", "--json"]):
            with mock.patch.object(sys, "argv", ["shepherdr-task", *argv]), contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(), 1, argv)
        self.assertIn("never from an agent's terminal", out.getvalue())
        self.assertEqual(len(self.starts()), before, "nothing started")
        self.assertNotIn("review_retries", self.task)
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
