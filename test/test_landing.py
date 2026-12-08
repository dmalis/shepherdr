"""A handed-in task lands by the repo's switches, and waits only for what is the person's (dmalis/shepherdr#730, slice 2;
docs/specs/last-mile.md, "Slice 2 as built"): landing.py, the one policy ready, the merge guard, Accept and the tick
ask.

The same throwaway git repo, fake hc and made-up Codex logs as test_review_records.py's ReviewedStartsAndRecords (its
setUp and helpers reused as class attributes, never subclassed, so its own tests don't run twice). gh is always a
fake; nothing starts, reads or types into a real agent."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import landing, overrides, proof_hold, review_decide, review_records, review_slots, vision_hold  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from cmdspace import commands  # noqa: E402
import shepherdr_task.settings as settings_mod  # noqa: E402
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
import shepherdr_task.feedback as feedback  # noqa: E402
import test_review_records  # noqa: E402  (its class reused below, never imported by name: it would run here too)
from shepherdr_task.review_ledger import carried_over as CARRIED_OVER  # noqa: E402  (the real one, before any patch)

NONE = "Nothing at or above major.\nAsk me first: none\nVerdict: nothing to fix"
MUST = "1. major: the login still says broken.\nAsk me first: none\nVerdict: must fix"
BILLING = "Nothing at or above major.\nAsk me first: billing\nVerdict: nothing to fix"
NO_LINE = "Nothing at or above major.\nVerdict: nothing to fix"


def github_as(view, calls, merge=(True, "", "")):
    """gh as a merge calls it: the pull request's destination read right before the merge call (github_port.GhCli.merge)
    answers the view() it merges on, as GitHub shows it then; the merge answers `merge`. calls: every call, in order."""
    def gh(*args):
        calls.append(args)
        if args[:2] == ("pr", "view") and "--json" in args:
            return True, json.dumps({"baseRefName": (view() or {}).get("baseRefName")}), ""   # --json baseRefName
        return merge if args[:2] == ("pr", "merge") else (True, "", "")
    return gh


def bound(t):
    """What a task's Accept binds: its head and its base (not whether GitHub has shown it yet)."""
    return {k: t["landing_accepted"][k] for k in ("head", "base")}


class Base(unittest.TestCase):
    _r = test_review_records.ReviewedStartsAndRecords
    git, commit, reviewed, answer = _r.git, _r.commit, _r.reviewed, _r.answer

    def setUp(self, _setup=_r.setUp):
        _setup(self)
        self.rounds = 1
        self.task["landing_v"] = landing.V   # its brief took this policy (settings.keep_review, review_records.brief_words)
        self.task["pr"] = {"number": 7, "repo": "o/r", "url": "u7", "base": "main"}
        self.use("decides")
        # vision and proof are their own seams (test_vision_hold, proof_hold's tests): nothing holds unless a test says
        self.vision = self.proof = None
        for mod in (vision_hold, proof_hold):
            p = mock.patch.object(mod, "policy", lambda s, t, merge, _m=mod: "ask" if self.held(_m) else merge)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(proof_hold, "asked", lambda s, t: bool(self.proof))   # landing.current() reads it live
        p.start()
        self.addCleanup(p.stop)
        # the settings file: Merge Everywhere is on its own when checks pass, unless a test says otherwise
        # (dmalis/shepherdr#882: Shepherdr's own default is Your Assistant decides, MergeAssistantDecides below)
        self.settings_file = os.path.join(self.root, "settings.json")
        p = mock.patch.object(settings_mod, "SETTINGS", self.settings_file)
        p.start()
        self.addCleanup(p.stop)
        self.settings({"merge": "checks"})
    del _r

    def settings(self, tasks):
        """Everywhere's task settings in the settings file ({}: none, Shepherdr's defaults)."""
        with open(self.settings_file, "w") as f:
            json.dump({"everywhere": {"tasks": tasks}}, f)

    def held(self, mod):
        return self.vision if mod is vision_hold else self.proof

    def use(self, mode, items=()):
        """What its brief kept (landing.keep): When review isn't fully green and Ask me first for."""
        self.task["brief_landing"] = {"not_green": mode, "not_green_by": "repo", "ask_first": list(items)}

    def head(self):
        self.task["head"] = self.git(self.wt, "rev-parse", "HEAD")
        return self.task["head"]

    def round(self, words, what="fixed"):
        """Commit, start its reviewer, answer, record: the commit."""
        a = self.commit(what)
        self.reviewed()
        self.answer(self.task["review_launches"][-1], words)
        self.reviewed()
        return a

    def ready(self):
        """ready's review check (review_records.refusal, then Merge's: landing.merge_at_ready, as commands.cmd_ready
        chains them): None when ready takes the commit, else its words."""
        self.head()
        return (review_records.refusal(self.store, self.task, self.wt, commands.review_refusal, lambda *x: False)
                or landing.merge_at_ready(self.store, self.task, lambda *x: False))

    def policy(self, merge="auto"):
        self.head()
        return landing.policy(self.store, self.task, merge)

    def decide(self, how, words=""):
        a = self.task["ask"]
        return landing.answer(self.store, self.task, a["id"], how, words, "assistant")


class ReviewPassed(Base):

    def test_it_lands_as_merge_says_with_its_record(self):
        a = self.round(NONE)
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("landing_held", self.task)
        self.assertEqual(self.task["landing_checked"], a)
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))
        self.assertEqual(settings_mod.merge_policy(self.store, self.task), "checks", "every reader sees it merge")
        rec = landing.record(self.store, self.task, a)
        self.assertEqual([rec["review"], rec["by"], rec["deferred"]], ["passed", "shepherdr", []])
        words = landing.text(rec)
        self.assertTrue(words.startswith(landing.REC_START) and words.endswith(landing.REC_END))
        self.assertIn("- Review: passed\n- Deferred: nothing\n- Merged by: Shepherdr", words)

    def test_the_reviewer_prompt_asks_for_the_line_with_ban_risk_built_in(self):
        self.use("decides", ["billing"])
        self.commit("fixed")
        self.reviewed()
        prompt = self.hc.calls[-1][-1]
        self.assertIn("- " + landing.BUILT_IN, prompt)
        self.assertIn("- billing", prompt)
        self.assertIn("Ask me first: none", prompt)
        self.assertNotIn("Risky change", prompt)

    def test_the_line_parsed(self):
        self.assertEqual(landing.parse(NONE), [])
        self.assertEqual(landing.parse("**Ask me first:** billing; public API.\nVerdict: nothing to fix"), ["billing", "public API"])
        self.assertIsNone(landing.parse(NO_LINE))


class ShepherdrDecides(Base):
    """`decides`: one decision request to the Assistant at ready, bound to the commit and the base."""

    def must_fix_used(self):
        a = self.round(MUST)
        why = self.ready()
        self.assertIn("so Shepherdr decides before ready takes it", why)
        ask = self.task["ask"]
        self.assertEqual(ask["landing"], a)
        self.assertEqual(ask["choices"], ["Merge", "Merge and file a follow-up", "One targeted fix"])
        self.assertIn(f"git diff", ask["q"])
        self.assertIn("Fixes since: 0 of 1", ask["q"])
        self.assertEqual(self.ready(), why, "the same request while it is unanswered, never a second")
        return a

    def test_merge(self):
        a = self.must_fix_used()
        self.assertIn("merges as it is", self.decide("merge"))
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("checks"), "checks")
        rec = landing.record(self.store, self.task, a)
        self.assertEqual(rec["review"], "unreviewed_fix")
        self.assertIn("checked by Shepherdr", landing.text(rec))

    def test_merge_and_a_follow_up_saved_first_then_filed_then_started(self):
        a = self.must_fix_used()
        # #1173 (item 6): what the request, the answer and the Assistant's brief say is what happens: a Found row on the
        # Feedback page, filed and started on the person's yes there, never "filed for you"
        self.assertIn("goes to the Feedback page's Found list, filed and started once the person says yes there",
                      self.task["ask"]["q"])
        brief = open(os.path.join(ROOT, "templates", "assistant.md")).read()
        self.assertIn("files and starts it once the person says yes there; never file or add it by hand", brief)
        self.assertNotIn("filed and started for you", brief)
        self.assertIn("goes to the Feedback page as a follow-up, filed once the person says yes there",
                      self.decide("follow-up", "Say fixed on the error page too"))
        [f] = self.task["follow_ups"]
        self.assertEqual([f["state"], f["head"]], ["intent", a])
        self.assertIsNone(self.ready())
        self.assertIn("Say fixed on the error page too (filing pending)", landing.text(landing.record(self.store, self.task, a)))
        # filed through Feedback's Found rows (the existing issue gate): #n only once its post is confirmed
        rows = {}

        @contextlib.contextmanager
        def problems():
            yield rows
        with mock.patch.object(feedback, "problems", problems), \
                mock.patch.object(feedback, "add_report", lambda ps, key, rep, fix=None, kind=None: ps.setdefault(key, {"line": rep["line"]})), \
                mock.patch.object(feedback, "problems_read", lambda: rows):
            landing.follow_ups_pass(self.store, self.task)
            self.assertEqual(f["state"], "found")
            self.assertIn("filing pending", landing.deferred_words(landing.deferred(self.task)[0]))
            landing.follow_ups_pass(self.store, self.task)
            self.assertEqual(f["state"], "found", "not posted yet: never a number")
            rows[f["key"]]["post"] = {"state": "posted", "url": "https://github.com/o/r/issues/41"}
            landing.follow_ups_pass(self.store, self.task)
            self.assertEqual([f["state"], f["issue"]], ["filed", 41])
            self.assertIn("(#41)", landing.text(landing.record(self.store, self.task, a)))
            self.assertEqual(f["repo"], "o/r", "the repo its issue is in, from the post's link")
            # Triage's task for #41 in another repo, then one for this repo only queued: neither is "started"
            other = {"id": 3, "title": "Elsewhere", "state": "running", "started": 1,
                     "triage_fix": {"repo": "x/y", "issue": 41, "kind": "bug"}}
            mine = {"id": 2, "title": "Say fixed", "state": "queued", "triage_fix": {"repo": "O/R", "issue": 41, "kind": "bug"}}
            self.store.data["tasks"] += [other, mine]
            landing.follow_ups_pass(self.store, self.task)
            self.assertEqual(f["state"], "filed", "another repo's #41, or a queued task, isn't its start")
            mine.update(state="running", started=1)
            with mock.patch.object(landing, "refresh", wraps=landing.refresh) as refresh:
                landing.follow_ups_pass(self.store, self.task)
            self.assertEqual(f["state"], "started")
            refresh.assert_called_once()   # the move rewrites its pull request's record
            self.assertIn("(#41, started)", landing.text(landing.record(self.store, self.task, a)))

    def test_filing_that_fails_stays_filing_pending_and_is_tried_again(self):
        a = self.must_fix_used()
        self.decide("follow-up", "Say fixed on the error page too")

        def broken():
            raise OSError("the Feedback file can't be written")
        report = {}
        with mock.patch.object(feedback, "problems", broken):
            landing.follow_ups_pass(self.store, self.task, report)
        [f] = self.task["follow_ups"]
        self.assertEqual(f["state"], "intent")
        self.assertIn("can't be written", f["err"])
        self.assertEqual(report["follow_up_pending"], [self.store.ref(self.task)])
        self.assertIn("(filing pending)", landing.text(landing.record(self.store, self.task, a)))

    def test_one_targeted_fix_then_a_new_decision_on_the_new_commit_and_never_a_second_fix(self):
        a = self.must_fix_used()
        self.assertIn("one targeted fix", self.decide("fix", "Say fixed on the error page"))
        self.assertIn("asked for one targeted fix on", self.ready(), "nothing changed yet: its fix first")
        b = self.commit("the one fix")
        self.assertNotEqual(a, b)
        why = self.ready()
        self.assertIn("so Shepherdr decides", why, "a new commit: a new decision, no review round")
        self.assertEqual(self.task["ask"]["landing"], b)
        self.assertEqual(self.task["ask"]["choices"], ["Merge", "Merge and file a follow-up", "Put it on hold"])
        self.assertEqual(len(self.task["reviews"]), 1, "no round ran for it")
        with self.assertRaises(Fail):
            self.decide("fix", "another")
        self.decide("merge")
        self.assertIsNone(self.ready())

    def test_cant_decide_is_on_hold_a_visible_wait(self):
        a = self.must_fix_used()
        self.decide("hold", "the fix changes what the login page promises")
        self.assertIsNone(self.ready(), "it hands in")
        self.assertEqual(self.policy("auto"), "ask")
        self.assertEqual(landing.on_hold_line(self.task), "On hold: the fix changes what the login page promises")
        self.assertEqual(self.task["on_hold"]["next"], landing.ON_HOLD_NEXT)
        self.task["auto_merge"] = "auto"
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertNotIn("auto_merge", self.task)
        self.assertEqual(landing.queued_out(self.store, self.task), "On hold: the fix changes what the login page promises")
        # the person's own Accept still merges it, from the card that showed its hold (layer 8, changed on purpose)
        self.assertEqual(landing.merge_hold(self.store, self.task, a, accept=True), landing.HELD)
        self.task["landing_accepted"] = {"head": a, "base": "main", "held": landing.hold_mark(self.task)}
        self.assertIsNone(landing.merge_hold(self.store, self.task, a, accept=True))

    def test_a_new_push_or_a_new_base_asks_again(self):
        a = self.must_fix_used()
        self.decide("merge")
        self.assertIsNotNone(landing.decision(self.store, self.task, a))
        self.assertIsNone(landing.decision(self.store, self.task, "f" * 40), "another commit: not decided for")
        self.task["pr"]["base"] = "release"
        self.assertIsNone(landing.decision(self.store, self.task, a), "another base: asked again")
        self.assertIn("so Shepherdr decides", self.ready())
        self.task["pr"]["base"] = "main"
        self.commit("pushed after the decision")
        self.assertIn("so Shepherdr decides", self.ready())

    def test_a_merge_at_another_commit_than_decided_waits(self):
        a = self.must_fix_used()
        self.decide("merge")
        self.policy("auto")
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))
        self.assertEqual(landing.merge_hold(self.store, self.task, "e" * 40), landing.HELD)
        self.assertIn("another commit", self.task["waits_why"])

    def test_only_its_decision_wait_takes_land(self):
        self.must_fix_used()
        with self.assertRaises(Fail):
            landing.answer(self.store, self.task, "nope", "merge", "", "assistant")
        with self.assertRaises(Fail):
            self.decide("ship it")
        with self.assertRaises(Fail):
            self.decide("follow-up", "")


class AskMe(Base):

    def test_the_persons_card_with_review_again_and_merge_anyway(self):
        self.use("ask")
        a = self.round(MUST)
        why = self.ready()
        self.assertIn("so it waits for the person at ready (When review isn't fully green: Ask me)", why)
        ask = self.task["ask"]
        self.assertEqual(ask["choices"][:3], list(landing.ASK_CHOICES))
        self.assertEqual(overrides.ACTS["Merge anyway"], "land_merge")
        self.assertNotIn("landing", ask, "the person's card, not the Assistant's decision")
        # their Merge anyway: the decision for this commit, by them
        landing.answer(self.store, self.task, ask["id"], "merge", "", "person")
        self.assertIsNone(self.ready())
        self.assertEqual(landing.record(self.store, self.task, a, accept=True)["review"], "merged_anyway")


class MergeAnywayStillHeld(Base):
    """`merge` waives only the review result: what is the person's still holds."""

    def setUp(self):
        super().setUp()
        self.use("merge", ["billing"])

    def test_it_waives_the_review_result(self):
        self.use("merge")
        a = self.round(MUST)
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "auto")
        self.assertEqual(landing.record(self.store, self.task, a)["review"], "merged_anyway")

    def test_ask_me_first_named_or_no_line(self):
        self.rounds = 2   # two rounds: a second verdict on the next commit
        self.round(BILLING)
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("touches what you asked to see first: billing.", self.task["landing_held"]["why"])
        self.round(NO_LINE, "again")
        self.assertEqual(self.policy("checks"), "ask")
        self.assertIn("gave no Ask me first line", self.task["landing_held"]["why"])

    def test_a_list_and_no_reviewer_verdict_waits(self):
        self.commit("fixed")
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("no reviewer verdict speaks for this commit", self.task["landing_held"]["why"])

    def test_the_vision_file_and_missing_proof(self):
        self.round(NONE)
        self.assertEqual(self.policy("auto"), "auto")
        self.vision = True
        self.assertEqual(self.policy("auto"), "ask")
        self.vision, self.proof = None, True
        self.assertEqual(self.policy("auto"), "ask")

    def test_a_provider_refusal(self):
        self.round(NONE)
        with mock.patch.object(review_slots, "held", lambda t: {"claude": {"at": 1}}):
            self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("refused by its provider", self.task["landing_held"]["why"])

    def test_merge_ask_me_first_stays_the_persons(self):
        self.round(NONE)
        self.assertEqual(self.policy("ask"), "ask")


class AnAgentCantAccept(Base):

    def test_an_agents_accept_is_refused_while_a_hold_is_the_persons(self):
        self.use("decides", ["billing"])
        self.round(BILLING)
        self.policy("auto")
        agent = argparse.Namespace(by_agent=True)
        self.assertIn(landing.AGENT, landing.refused(self.store, self.task, agent))
        with mock.patch.object(vision_hold, "by_person", lambda args=None: True):
            self.assertIsNone(landing.refused(self.store, self.task, argparse.Namespace(by_agent=False)))

    def test_on_hold_and_merge_ask_me_first_too(self):
        self.task["on_hold"] = {"why": "x", "head": None}
        self.assertIn("On hold: x", landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))
        del self.task["on_hold"]
        self.task["state"] = "ready"
        with mock.patch.object(commands, "merge_policy", lambda s, t: "ask"):
            self.assertIn(landing.MERGE_ASK, landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))


BAN = ("Nothing at or above major.\n**Ask me first:** anything that could get an agent or provider account banned (it "
       "reads Claude Code's auth file)\nVerdict: nothing to fix")
BAN_ITEM = "anything that could get an agent or provider account banned (it reads Claude Code's auth file)"


class BanRiskSwitch(Base):
    """dmalis/shepherdr#730: Ban risk: Ask me holds a ban-risk flag for the person's Accept; My Assistant decides (Shepherdr's
    default since Prototype's became its defaults, layer 17a) sends it to the Assistant as its landing decision, the
    reviewer's ban-risk line first."""

    def decides(self, items=()):
        self.use("decides", items)
        self.task["brief_landing"]["ban_risk"] = "decides"

    def flagged(self):
        """A round whose reviewer flags ban risk, then ready: its words."""
        self.round(BAN)
        return self.ready()

    def test_a_line_that_only_repeats_the_rule_flags_nothing(self):
        """dmalis/shepherdr#1173 (item 4): a reviewer that echoes the settings line's rule ("Ask me first: anything
        that could get an agent or provider account banned", with or without "(AGENTS.md)") names nothing in the change:
        no flag, no landing decision, it hands in as a passed review."""
        self.decides()
        for echo in ("anything that could get an agent or provider account banned",
                     "**Anything that could get an agent or provider account banned (AGENTS.md).**",
                     "only anything that could get an agent or provider account banned",
                     "only a change to how an agent signs in, its tokens, its config files"):
            with self.subTest(echo=echo):
                words = f"Nothing at or above major.\nAsk me first: {echo}\nVerdict: nothing to fix"
                self.assertEqual(landing.parse(words, explicit=True), [], "an echo of the rule or the prompt is no item")
        self.assertEqual(landing.parse("Ask me first: ban risk: it stores the agent's token; billing\n", explicit=True),
                         ["ban risk: it stores the agent's token", "billing"], "the explicit form, and another item")
        self.round("Nothing at or above major.\nAsk me first: anything that could get an agent or provider account "
                   "banned\nVerdict: nothing to fix")
        self.assertEqual(landing.ban_flags(self.store, self.task), [])
        self.assertIsNone(self.ready(), "no decision request: it hands in")
        self.assertNotIn("landing", self.task.get("ask") or {})

    def test_a_round_asked_before_the_explicit_form_keeps_its_flag(self):
        """#1173's review: a reviewer launched under the old prompt was told to name the item in the rule's own words,
        so its line still flags: only a round whose launch asked for `ban risk: <what>` reads an echo as none."""
        self.decides()
        self.assertEqual(landing.parse(BAN), [BAN_ITEM], "as an old round's record reads it")
        with mock.patch.object(review_records, "line_asked", lambda s, t: {"ask_first_line": True}):
            self.round("1. major: it rewrites the agent's sign-in token file.\nAsk me first: anything that could get an "
                       "agent or provider account banned (AGENTS.md)\nVerdict: nothing to fix")
        self.assertEqual(landing.ban_flags(self.store, self.task),
                         ["anything that could get an agent or provider account banned (AGENTS.md)"])
        self.assertIn("flagged a possible ban risk", self.ready())

    def test_an_explicit_ban_risk_flag_still_counts(self):
        """#1173: the flag the reviewer's prompt asks for, `ban risk: <what in this change does it>`, is a flag."""
        self.decides()
        self.round("Nothing at or above major.\nAsk me first: ban risk: it rewrites how the agent's token is stored\n"
                   "Verdict: nothing to fix")
        self.assertEqual(landing.ban_flags(self.store, self.task), ["ban risk: it rewrites how the agent's token is stored"])
        self.assertIn("flagged a possible ban risk", self.ready())

    def test_the_reviewers_prompt_says_what_the_rule_names_and_how_to_flag_it(self):
        """#1173: the reviewer's brief names what the ban-risk rule covers, that plain application code isn't it, and
        the explicit form a flag takes."""
        self.decides()
        p = landing.prompt_words(self.store, self.task)
        for words in ("signs in", "tokens", "config files", "screens", "plan usage", "plain application code",
                      "ban risk: <what in this change does it>", "never copy this list"):
            self.assertIn(words, p)

    def test_my_assistant_decides_is_the_default(self):
        self.task.pop("brief_landing")
        self.assertEqual(landing.ban_risk(self.store, self.task)[0], "decides", "Prototype's, Shepherdr's default")
        landing.keep(self.store, self.task)
        self.assertEqual(self.task["brief_landing"]["ban_risk"], "decides", "its brief keeps it")

    def test_ask_me_holds_for_the_person(self):
        self.settings({"merge": "checks", "ban_risk": "ask"})   # Ban risk: Ask me, set
        self.task.pop("brief_landing")
        self.assertEqual(landing.ban_risk(self.store, self.task)[0], "ask", "the setting")
        landing.keep(self.store, self.task)
        self.assertEqual(self.task["brief_landing"]["ban_risk"], "ask", "its brief keeps it")
        self.use("decides")
        self.task["brief_landing"]["ban_risk"] = "ask"   # what its brief kept under Ask me
        a = self.round(BAN)
        self.assertIsNone(self.ready(), "no decision request: it hands in")
        self.assertNotIn("landing", self.task.get("ask") or {})
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn(landing.ASKED, self.task["landing_held"]["why"])
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertIn(landing.AGENT, landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))

    def test_my_assistant_decides_asks_it_with_the_ban_line_first_and_merges_on_merge(self):
        self.decides()
        why = self.flagged()
        self.assertIn("flagged a possible ban risk", why)
        self.assertIn("your Assistant has the decision", why)
        ask = self.task["ask"]
        q = ask["q"]
        self.assertTrue(q.startswith(f"{self.store.name(self.task)}: its reviewer flagged a possible ban risk on "), q)
        self.assertIn(f"\"Ask me first: {BAN_ITEM}\"", q)
        self.assertLess(q.index("Ask me first:"), q.index("Decide its landing"), "the ban-risk line first")
        self.assertIn(landing.BAN_HOLD_WHEN, q)
        self.assertNotIn("isn't fully green", q, "review passed: only the flag is asked")
        self.assertIn("Put it on hold", ask["choices"])
        self.assertEqual(ask["landing"], self.task["head"])
        self.assertEqual(self.ready(), why, "the same request while it is unanswered")
        # nothing merges around it, and an agent's Accept is refused, while it is undecided
        self.assertEqual(landing.merge_hold(self.store, self.task, ask["landing"]), landing.HELD)
        self.assertIn(landing.BAN_UNBOUND, self.task["waits_why"])
        self.assertIn(landing.AGENT, landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))
        self.assertIn("ban-risk flag settled", self.decide("merge"))
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "auto", "Merge's own: no Accept waited for")
        self.assertNotIn("landing_held", self.task)
        self.assertIsNone(landing.merge_hold(self.store, self.task, ask["landing"]))

    def test_its_hold_still_holds_for_the_person(self):
        self.decides()
        a = self.round(BAN)
        self.ready()
        self.decide("hold", "it reads Claude Code's auth file")
        self.assertIsNone(self.ready(), "it hands in")
        self.assertEqual(self.policy("auto"), "ask")
        self.assertEqual(landing.on_hold_line(self.task), "On hold: it reads Claude Code's auth file")
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertIn("On hold", landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))
        self.assertEqual(landing.ban_words(self.store, self.task), "", "nothing landed on its decision")
        # layer 8 (changed on purpose): the person's own Accept merges it from the card that showed its hold only
        self.assertEqual(landing.merge_hold(self.store, self.task, a, accept=True), landing.HELD)
        self.task["landing_accepted"] = {"head": a, "base": "main", "held": landing.hold_mark(self.task)}
        self.assertIsNone(landing.merge_hold(self.store, self.task, a, accept=True), "the person's own Accept merges it")

    def test_the_hand_in_record_and_daily_note_list_the_decision(self):
        from shepherdr_task import daily_note
        self.decides()
        a = self.round(BAN)
        self.ready()
        self.decide("follow-up", "Read the sign-in state through the CLI's documented command")
        self.assertIsNone(self.ready())
        want = f"Ban risk flagged: Ask me first: {BAN_ITEM}; landed on the Assistant's decision."
        self.assertEqual(landing.ban_words(self.store, self.task), " " + want)
        self.assertIn("msg += landing.ban_words(s, t)", __import__("inspect").getsource(commands.finalize))
        rec = landing.record(self.store, self.task, a)
        self.assertIn("- " + want.rstrip("."), landing.text(rec))
        self.task.update(merged=True, title="Read the sign-in")
        [line, _] = daily_note.merge_line(self.task, rec)
        self.assertIn("ban risk flagged: Ask me first: " + BAN_ITEM + "; landed on the Assistant's decision", line)

    def test_with_rounds_left_it_is_asked_too(self):
        self.rounds = 2
        self.decides()
        self.assertIn("your Assistant has the decision", self.flagged())
        # a fix goes through a round while rounds are left: no targeted fix offered, nor taken
        ask = self.task["ask"]
        self.assertEqual(ask["choices"], ["Merge", "Merge and file a follow-up", "Put it on hold"])
        self.assertIn("review rounds are left", ask["q"])
        with self.assertRaises(Fail):
            self.decide("fix", "drop the auth file read")
        self.assertNotIn("outcome", self.task["ask"])

    def test_an_item_off_an_empty_list_is_the_assistants_to_land(self):
        """"Fix the uninstall call flood" sat 1 h 39 min: the person's own list was empty, so its reviewer was asked only
        about ban risk, and named "session tokens" (its repo's AGENTS.md wants such a change reviewed). That item was held
        for the person's Accept, though Ban risk: My Assistant decides and When review isn't fully green: merge anyway
        left its landing to the Assistant. With no item of the person's, whatever a reviewer names is its reading of
        the built-in item: its Assistant's landing decision."""
        self.decides()
        self.task["brief_landing"]["not_green"] = "merge"
        a = self.round("1. blocker: a reinstall can break.\nAsk me first: session tokens\nVerdict: must fix")
        why = self.ready()
        self.assertIn("your Assistant has the decision", why)
        ask = self.task["ask"]
        self.assertEqual(ask["landing"], a)
        self.assertIn("\"Ask me first: session tokens\"", ask["q"])
        # it says plainly whose it is, and the Assistant can't hand it up to the developer by accident
        self.assertIn("This decision is yours: its settings leave its landing to you, and the developer's Accept is "
                      "not needed.", ask["q"])
        self.assertLess(ask["q"].index("This decision is yours"), ask["q"].index("Decide its landing"))
        self.assertIn("is its landing decision", landing.alert_refused(self.task, "SD-1", ask["id"]))
        # late: its Assistant is nudged again with how to answer, never told to hand it up
        from shepherdr_task import news
        self.task["wait"]["deadline"] = 1
        mark, words = news.late_wait(self.task, "SD-1")
        self.assertEqual(mark, f"late-wait:{ask['id']}:{self.task['wait'].get('gen', 1)}")
        self.assertIn(f"shepherdr-task answer SD-1 --wait {ask['id']} --land", words)
        self.assertIn("the developer's Accept is not needed", words)
        self.assertNotIn("hand it up", words)
        self.assertNotIn("landing_held", self.task)
        # undecided, it waits for its Assistant, never for the person's Accept
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertIn(landing.BAN_UNBOUND, self.task["waits_why"])
        self.assertNotIn(landing.ASKED, self.task["waits_why"])
        # the words the app reads as its Assistant's wait ("Waiting on Shepherdr"), never the developer's Accept
        # (web/shared/applies.ts assistantLands, which web/shared/applies.test.ts checks with these same words)
        self.assertTrue(self.task["waits_why"].startswith("Waits for its Assistant's landing decision: "))
        self.assertNotIn("your Accept", self.task["waits_why"])
        self.decide("merge")
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "auto", "it lands on its Assistant's decision, no Accept waited for")
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))

    OLD_HOLD = "Waits for you to merge it: its reviewer says it touches what you asked to see first: session tokens."

    def saved_hold(self, items=()):
        """A Ready task as the old rule left "Fix the uninstall call flood": its reviewer named "session tokens", and
        ready saved that as the person's hold."""
        self.decides(items)
        self.task["brief_landing"]["not_green"] = "merge"
        a = self.round("1. blocker: a reinstall can break.\nAsk me first: session tokens\nVerdict: must fix")
        self.head()
        self.task.update(state="ready", landing_held={"head": a, "why": self.OLD_HOLD}, waits_why=self.OLD_HOLD)
        return a

    def test_a_hold_saved_by_the_old_rule_is_judged_again_and_lands_on_its_assistants_decision(self):
        """the tick's next read of its pull request (rejudge) opens its Assistant's decision, the task still Ready and
        its wait the Assistant's; the answer lands it on the read after, no worker needed (one may be gone), no state
        put back by hand"""
        a = self.saved_hold()
        asked = landing.rejudge(self.store, self.task)
        self.assertTrue(asked and asked["landing"] == a, "its Assistant's landing decision, opened now")
        self.assertIn(landing.YOURS, asked["q"])
        self.assertTrue(self.task["landing_held"]["why"].startswith(landing.ASSISTANT_LANDS + ": "), "never the person's")
        self.assertEqual(self.task["waits_why"], self.task["landing_held"]["why"], "its card and Merge row: today's words")
        self.assertEqual(self.task["state"], "ready", "Ready, its request standing")
        self.assertIsNone(landing.rejudge(self.store, self.task), "asked once")
        self.assertNotIn("auto_merge", self.task, "nothing merges before its answer")
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        # its Assistant answers; the next read lands it as Merge says, no Accept and no worker waited for
        self.decide("merge")
        self.assertIsNone(landing.rejudge(self.store, self.task))
        self.assertNotIn("landing_held", self.task)
        self.assertEqual(self.task["auto_merge"], "checks")
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))

    def test_a_saved_hold_answered_with_one_fix_is_not_asked_again_before_the_fix(self):
        """round 2: --land fix on a re-judged hold: the fix is its worker's (or the next one's) first; the next read
        opens no second decision on the same commit"""
        self.saved_hold()
        asked = landing.rejudge(self.store, self.task)
        self.decide("fix", "keep the reinstall path working")
        self.task["ask"]["outcome"] = {"how": "land"}   # as asks.cmd_answer marks it
        self.assertIsNone(landing.rejudge(self.store, self.task), "no second decision on the same commit")
        self.assertEqual(self.task["ask"]["id"], asked["id"])
        self.assertIsNone(landing.alert_refused(self.task, "SD-1"), "no landing request open again")
        self.assertNotIn("auto_merge", self.task, "and nothing merges before the fix")

    def test_a_saved_hold_answered_with_its_worker_back_lands_too(self):
        """a worker that is there says ready again on the answer: the same landing, by ready's own policy"""
        a = self.saved_hold()
        landing.rejudge(self.store, self.task)
        self.decide("merge")
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("checks"), "checks")
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))

    def test_a_ready_task_s_standing_request_is_late_and_asked_again_like_any_wait(self):
        """its request stands: past its Late after the news pass reads it late, with how to answer, whatever the task
        shows (Ready, or Working while its checks run)"""
        from shepherdr_task import news
        self.saved_hold()
        asked = landing.rejudge(self.store, self.task)
        self.task["wait"]["deadline"] = 1
        for shown in ("ready", "working"):
            with self.subTest(shown=shown), mock.patch.object(
                    news, "view", lambda s, t, live=None, helpers=(): {"status": shown, "needs": None, "why": None}):
                v, event, stall = news.news_state(self.store, self.task, [])
                self.assertEqual(stall[0], f"late-wait:{asked['id']}:{self.task['wait'].get('gen', 1)}")
                self.assertIn("--land", stall[1])

    def test_a_saved_hold_that_is_still_the_persons_stays(self):
        self.saved_hold(["session tokens"])
        self.assertIsNone(landing.rejudge(self.store, self.task))
        self.assertEqual(self.task["landing_held"]["why"], f"{landing.ASKED}: session tokens.")
        self.assertEqual(self.task["waits_why"], f"{landing.ASKED}: session tokens.")
        self.assertEqual(self.task["state"], "ready")
        self.assertNotIn("landing", self.task.get("ask") or {})
        self.assertNotIn("auto_merge", self.task)

    def outcome(self, ban, items, line):
        """One round whose reviewer's Ask me first line is `line`, under Ban risk `ban` and the person's own `items`:
        "assistant" (a landing decision request opened at ready), "person" (held for their Accept, its why) or
        "nobody" (it lands as Merge says)."""
        self.setUp()
        self.decides(items)
        self.task["brief_landing"]["ban_risk"] = ban
        self.round(f"Nothing at or above major.\nAsk me first: {line}\nVerdict: nothing to fix")
        why = self.ready()
        if why:
            self.assertIn("your Assistant has the decision", why)
            self.assertIn(f"\"Ask me first: {line}\"", self.task["ask"]["q"], "the reviewer's own words")
            return "assistant"
        self.assertNotIn("landing", self.task.get("ask") or {})
        if self.policy("auto") == "ask":
            return "person", self.task["landing_held"]["why"]
        return "nobody"

    def test_the_switch_matrix_for_words_the_list_may_not_hold(self):
        """Ban risk (decides, ask, off) x the person's own items (none, related, unrelated), the reviewer naming
        "session tokens": one of theirs holds for them; words the list doesn't hold are always its Assistant's landing
        decision, in the reviewer's words, never a hold they never listed and never dropped."""
        for ban in ("decides", "ask", "off"):
            for items, want in (((), "assistant"), (["session tokens"], "person"), (["billing"], "assistant")):
                with self.subTest(ban=ban, items=items):
                    got = self.outcome(ban, items, "session tokens")
                    # Off with no items of theirs: no reviewer is asked for the line (#801); one it gives anyway is
                    # read all the same, never discarded
                    self.assertEqual(bool(landing.prompt_words(self.store, self.task)), not (ban == "off" and not items))
                    if want == "person":
                        self.assertEqual(got, ("person", f"{landing.ASKED}: session tokens."))
                    else:
                        self.assertEqual(got, "assistant")
                        q = self.task["ask"]["q"]
                        self.assertIn("names what the Ask me first list doesn't hold", q)
                        self.assertIn(landing.YOURS, q)
                        # what makes it theirs is named, so the Assistant holds it for them when it is
                        self.assertEqual("billing" in q, bool(items))
                        self.assertEqual("Ban risk: Ask me" in q, ban == "ask")

    def test_the_switch_matrix_for_ban_risk(self):
        """A ban-risk line: My Assistant decides -> its Assistant; Ask me -> the person; Off -> nobody, said in the
        hand-in and in reviewed's words (never dropped silently). The person's own items beside it change nothing."""
        for items in ((), ["billing"]):
            for ban, want in (("decides", "assistant"), ("ask", "person"), ("off", "nobody")):
                with self.subTest(ban=ban, items=items):
                    got = self.outcome(ban, items, BAN_ITEM)
                    self.assertEqual(got if isinstance(got, str) else got[0], want)
                    if want == "nobody":   # asked or given unasked: said as holding nothing, never dropped silently
                        self.assertEqual(landing.ban_said(self.store, self.task),
                                         f"Ban risk is off: its reviewer named {BAN_ITEM}, and nothing waited for it.")
                        words = review_records.risk_words({"ask_first": [BAN_ITEM]}, self.store, self.task)
                        self.assertIn("Ban risk is off, so it holds nothing.", words)

    def test_mixed_flags(self):
        """One of the person's own beside anything holds for them, every item listed; ban risk beside words the list
        doesn't hold goes to the Assistant under My Assistant decides, to the person under Ask me; under Off the words
        go to the Assistant, the ban-risk item said as holding nothing."""
        got = self.outcome("decides", ["billing"], "billing; session tokens")
        self.assertEqual(got, ("person", f"{landing.ASKED}: billing; session tokens."))
        self.assertEqual(self.outcome("decides", (), f"{BAN_ITEM}; session tokens"), "assistant")
        self.assertIn("names what the Ask me first list doesn't hold", self.task["ask"]["q"])
        got = self.outcome("ask", (), f"{BAN_ITEM}; session tokens")
        self.assertEqual(got[0], "person")
        self.assertIn(BAN_ITEM, got[1])
        self.assertEqual(self.outcome("off", ["billing"], f"{BAN_ITEM}; session tokens"), "assistant")
        words = review_records.risk_words({"ask_first": [BAN_ITEM, "session tokens"]}, self.store, self.task)
        self.assertIn("your Assistant decides its landing, not the person.", words)
        self.assertIn(f"Ban risk is off, so {BAN_ITEM} holds nothing.", words)

    def test_another_item_named_with_it_still_holds_for_the_person(self):
        self.decides(["billing"])
        self.round("Nothing at or above major.\nAsk me first: billing; " + BAN_ITEM + "\nVerdict: nothing to fix")
        self.assertIsNone(self.ready(), "the person's hold: no request to the Assistant")
        self.assertNotIn("landing", self.task.get("ask") or {})
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("billing; " + BAN_ITEM, self.task["landing_held"]["why"])

    def test_the_settings_say_it_and_no_task_can_set_it_for_itself(self):
        from shepherdr_task import assistant_settings, settings
        self.assertEqual(settings.DEFAULTS["tasks"][landing.BAN_KEY], "decides", "Prototype's, Shepherdr's default")
        # its brief's Settings block names it; Ask me first for says ban risk is the Assistant's while it decides
        self.task["brief_landing"]["ban_risk"] = "ask"   # its brief kept Ask me
        rows = {r[0]: r for r in landing.lines(self.store, self.task)}
        self.assertEqual(rows[landing.BAN_LABEL][2], "ask")
        self.decides()
        rows = {r[0]: r for r in landing.lines(self.store, self.task)}
        self.assertEqual(rows[landing.BAN_LABEL][1], landing.BAN_WORDS["decides"])
        self.assertIn("ban risk as Ban risk says", rows[landing.ASK_FIRST_LABEL][1])
        # the Assistant's note, kept short (#603): Ask me and My Assistant decides (the default) are said in Ask me first
        # for's words, a row only at Off; its request says when to hold (BAN_HOLD_WHEN)
        keys = lambda cfg: {r[0]: r for r in assistant_settings.landing_rows(cfg)}
        self.assertNotIn("ban_risk", keys({"tasks": {"ban_risk": "ask"}}))
        self.assertNotIn("ban_risk", keys({"tasks": {}}))
        self.assertIn("and always ban risk", keys({"tasks": {"ban_risk": "ask", "ask_first_for": ["billing"]}})["ask_first"][2])
        got = keys({"tasks": {"ban_risk": "decides", "ask_first_for": ["billing"]}})
        self.assertIn("billing; ban risk: yours at ready", got["ask_first"][2])
        self.assertIn("off (no ban-risk check", keys({"tasks": {"ban_risk": "off"}})["ban_risk"][2])
        self.assertIn("plan usage", landing.BAN_HOLD_WHEN)
        # a task's own --set can't loosen it
        self.settings({"merge": "checks", "ban_risk": "ask"})   # Ban risk: Ask me, set
        self.task.pop("brief_landing")
        self.task["set"] = {"ban_risk": "decides"}
        self.assertEqual(landing.ban_risk(self.store, self.task)[0], "ask")
        with self.assertRaises(Fail):
            settings.set_task({}, "ban_risk", "decides")

    def test_an_item_not_said_as_ban_risk_is_the_persons(self):
        self.decides(["provider accounts"])
        self.assertTrue(landing.is_ban(self.store, self.task, landing.BUILT_IN))
        self.assertTrue(landing.is_ban(self.store, self.task, "could get the Codex account banned"))
        self.assertFalse(landing.is_ban(self.store, self.task, "provider accounts"), "the person's own item")
        self.assertFalse(landing.is_ban(self.store, self.task, "touches billing; banner copy"))

    def test_its_hold_holds_at_once_at_every_merge_point(self):
        """review blocker 1: --land hold holds from its answer on, before its worker hands in again, and is On hold
        even while proof is missing too"""
        self.decides()
        a = self.round(BAN)
        self.ready()
        self.decide("hold", "it reads Claude Code's auth file")
        # GitHub's merge (merge_guard) and the queue, before ready runs again
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertEqual(self.task["waits_why"], "On hold: it reads Claude Code's auth file.")
        self.assertEqual(landing.current(self.store, self.task, a), "On hold: it reads Claude Code's auth file")
        self.assertIsNotNone(landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))
        # proof missing as well: still On hold, for the person, its words on the card
        self.proof = True
        self.assertEqual(self.policy("auto"), "ask")
        self.assertEqual(landing.on_hold_line(self.task), "On hold: it reads Claude Code's auth file")
        self.assertNotIn("landing_held", self.task, "held by its Assistant, never \"not decided\"")

    def test_a_decision_from_before_the_flag_doesnt_settle_it(self):
        """review blocker 2: a merge decided before any ban-risk flag, carried over a docs-only commit, doesn't land a
        round that flags ban risk: its Assistant is asked again, and it holds till then"""
        self.decides()
        self.round(MUST)
        self.ready()
        self.decide("merge")
        self.rounds = 2   # the person added a round (One more review round)
        os.makedirs(os.path.join(self.wt, "docs"), exist_ok=True)
        with open(os.path.join(self.wt, "docs", "login.md"), "w") as f:
            f.write("How the login reads the sign-in\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", "docs")
        b = self.head()
        self.assertEqual((landing.decision(self.store, self.task, b) or {}).get("answer"), "merge", "it carries")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], BAN)
        self.reviewed()
        self.assertEqual(landing.merge_hold(self.store, self.task, b), landing.HELD, "held before it is asked")
        why = self.ready()
        self.assertIn("flagged a possible ban risk", why or "")
        self.assertIn("Put it on hold", self.task["ask"]["choices"])
        self.decide("merge")
        self.assertIsNone(self.ready())
        self.assertIsNone(landing.merge_hold(self.store, self.task, b), "decided with the flag before it")
        # a later round that flags it again asks again
        self.assertTrue(landing.ban_covers(self.store, self.task, landing.decision(self.store, self.task, b)))
        with mock.patch.object(landing, "ban_mark", lambda s, t: -1):   # a newer round flagged it
            self.assertFalse(landing.ban_covers(self.store, self.task, landing.decision(self.store, self.task, b)))
            self.assertEqual(landing.merge_hold(self.store, self.task, b), landing.HELD)

    def test_a_persons_item_in_quotes_or_with_ban_in_it_stays_theirs(self):
        """review blocker 3: only "banned" or "ban risk" says the built-in item; any of the person's own items in it,
        quoted or not, keeps it theirs"""
        self.decides(["ban appeals"])
        for item in ("“ban appeals”", "**ban appeals**", "'Ban appeals' page copy",
                     "ban appeals: could get the Codex account banned"):
            self.assertFalse(landing.is_ban(self.store, self.task, item), item)
        self.assertFalse(landing.is_ban(self.store, self.task, "a ban on bots"), "a bare ban is no ban risk")
        self.assertTrue(landing.is_ban(self.store, self.task, "ban risk: it reads the auth file"))
        self.assertTrue(landing.is_ban(self.store, self.task, "“" + BAN_ITEM + "”"))

    def test_the_card_and_news_carry_the_decision(self):
        """review blocker 4: the hand-in's details (the person's card) and its ready news line say the flag it landed"""
        from shepherdr_task import news
        self.decides()
        self.round(BAN)
        self.ready()
        self.decide("merge")
        self.ready()
        want = f"Ban risk flagged: Ask me first: {BAN_ITEM}; landed on the Assistant's decision."
        got = landing.with_ban_note(self.store, self.task, "- Decided without you: nothing")
        self.assertEqual(got, f"- Decided without you: nothing\n- {want}")
        self.assertEqual(landing.with_ban_note(self.store, self.task, got), got, "once, never twice")
        self.assertEqual(landing.with_ban_note(self.store, self.task, None), f"- {want}")
        src = __import__("inspect").getsource(commands.cmd_ready)
        self.assertIn("landing.with_ban_note(s, t, t.get(\"details\"))", src)
        self.task.update(summary="Reads the sign-in", ban_landed=landing.ban_said(self.store, self.task))
        line = news.news_line(self.store, self.task, {}, "ready")
        self.assertIn("Reads the sign-in · " + want.replace("<", "‹").replace(">", "›"), line)
        # no ban decision: an earlier hand-in's line goes
        with mock.patch.object(landing, "decision", lambda *a, **k: None):
            self.assertEqual(landing.with_ban_note(self.store, self.task, got), "- Decided without you: nothing")

    def test_a_brief_from_before_the_switch_keeps_ask_me(self):
        """a brief kept before Ban risk existed has no ban_risk in it: Ask me, its value then, not today's setting"""
        with mock.patch.object(landing, "_layered", lambda *a: ("decides", "everywhere")):
            self.use("decides")
            self.assertEqual(landing.ban_risk(self.store, self.task), ("ask", None))
            self.task.pop("brief_landing")
            self.assertEqual(landing.ban_risk(self.store, self.task), ("decides", "everywhere"), "no brief: the setting")


class BanRiskOff(Base):
    """dmalis/shepherdr#801: Ban risk Off: no reviewer is asked about ban risk, a ban line holds nothing, nothing is
    decided for it; the person's own Ask me first items still hold."""

    def off(self, items=()):
        self.use("decides", items)
        self.task["brief_landing"]["ban_risk"] = "off"

    def prompt(self):
        self.commit("fixed")
        self.reviewed()
        return self.hc.calls[-1][-1]

    def test_the_reviewer_is_asked_nothing_about_ban_risk(self):
        self.off()
        prompt = self.prompt()
        self.assertNotIn(landing.BUILT_IN, prompt)
        self.assertNotIn("Ask me first", prompt, "nothing to ask: no line asked for")
        self.assertIn("the verdict line", prompt)
        self.assertNotIn("ask_first_line", self.task["review_launches"][-1])

    def test_with_items_of_the_persons_only_those_are_asked(self):
        self.off(["billing"])
        prompt = self.prompt()
        self.assertIn("- billing", prompt)
        self.assertNotIn(landing.BUILT_IN, prompt)
        self.assertTrue(self.task["review_launches"][-1].get("ask_first_line"))

    def test_no_line_holds_nothing_when_none_was_asked(self):
        self.off()
        self.round(NO_LINE)
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("landing_held", self.task)

    def test_a_ban_line_holds_nothing_and_asks_no_one(self):
        self.off()
        a = self.round(BAN)
        self.assertIsNone(self.ready(), "no decision request: it hands in")
        self.assertNotIn("landing", self.task.get("ask") or {})
        self.assertEqual(self.policy("auto"), "auto", "Merge's own: no Accept waited for")
        self.assertNotIn("landing_held", self.task)
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))
        # #1116: a line its reviewer gave unasked is said as holding nothing, never dropped silently
        self.assertIn("Ban risk is off: its reviewer named", landing.ban_words(self.store, self.task))
        self.assertIn("nothing waited for it", landing.ban_words(self.store, self.task))
        self.assertNotIn("Ban risk flagged", landing.text(landing.record(self.store, self.task, a)))

    def test_the_persons_item_named_beside_it_still_holds(self):
        self.off(["billing"])
        self.round("Nothing at or above major.\nAsk me first: billing; " + BAN_ITEM + "\nVerdict: nothing to fix")
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("billing", self.task["landing_held"]["why"])
        self.assertNotIn(BAN_ITEM, self.task["landing_held"]["why"])

    def test_the_workers_brief_promises_no_line_when_none_is_asked(self):
        """the worker's brief says a missing Ask me first line holds only while its reviewer is asked for one"""
        said = "keeps it from merging on its own"
        with mock.patch.object(review_records, "setting_on", lambda s, t: True):
            self.off()
            self.assertNotIn(said, review_records.brief_words(self.store, self.task, "ht", "/f"))
            self.off(["billing"])
            self.assertIn(said, review_records.brief_words(self.store, self.task, "ht", "/f"))
            self.use("decides")
            self.assertIn(said, review_records.brief_words(self.store, self.task, "ht", "/f"), "Ask me: as before")

    def test_the_persons_own_phrase_that_says_ban_risk_still_holds(self):
        """a phrase of the person's that names ban risk and ends in punctuation is theirs, not the built-in item"""
        own = "ban risk (provider accounts)"
        self.off([own])
        self.round("Nothing at or above major.\nAsk me first: " + own + "\nVerdict: nothing to fix")
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn(own, self.task["landing_held"]["why"])

    def test_the_brief_says_ban_risk_off_and_asks_no_check(self):
        from shepherdr_task import assistant_settings
        self.off()
        rows = {r[0]: r for r in landing.lines(self.store, self.task)}
        self.assertEqual(rows[landing.BAN_LABEL][1:3], (landing.BAN_WORDS["off"], "off"))
        self.assertTrue(rows[landing.BAN_LABEL][1].startswith("off"), "the block reads: Ban risk: off")
        self.assertNotIn(landing.ASK_FIRST_LABEL, rows, "no Ask me first line: none is asked")
        self.assertNotIn(landing.BUILT_IN, " ".join(r[1] for r in rows.values()))
        self.off(["billing"])
        rows = {r[0]: r for r in landing.lines(self.store, self.task)}
        self.assertTrue(rows[landing.ASK_FIRST_LABEL][1].startswith("billing: "))
        # the Assistant's note names Off, and Ask me first for leaves ban risk out
        got = {r[0]: r for r in assistant_settings.landing_rows({"tasks": {"ban_risk": "off", "ask_first_for": ["billing"]}})}
        self.assertTrue(got["ban_risk"][2].startswith("off"))
        self.assertNotIn("ban risk", got["ask_first"][2])

    def test_a_repos_value_wins_over_everywheres(self):
        from shepherdr_task import settings
        self.task.pop("brief_landing")
        path = os.path.join(self.root, "settings.json")
        repo = self.store.loc["folder"]
        for every, own, want in (("off", "ask", ("ask", "repo")), ("ask", "off", ("off", "repo")),
                                 ("off", None, ("off", "all"))):
            with open(path, "w") as f:
                json.dump({"everywhere": {"tasks": {"ban_risk": every}},
                           "repos": {repo: {"tasks": {"ban_risk": own}}} if own else {}}, f)
            with mock.patch.object(settings, "SETTINGS", path):
                self.assertEqual(landing.ban_risk(self.store, self.task), want, (every, own))

    def test_no_template_says_ban_risk_is_always_on_the_list(self):
        """Whether ban risk is asked is the switch's (the brief's Settings block, the reviewer's prompt): the worker's
        and reviewer's templates, built-in, shipped, an earlier one or one the person edited, never say it always is."""
        from shepherdr_task import templates
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        said = {"worker": "(and ban risk)", "reviewer": "ban risk is always on it"}
        d = os.path.join(self.root, "tpl")
        os.makedirs(d)
        for role, words in said.items():
            with open(os.path.join(root, "templates", f"{role}.md")) as f:
                shipped = f.read()
            self.assertNotIn(words, shipped)
            self.assertNotIn(words, templates.WORKER_MD if role == "worker" else templates.REVIEWER_MD)
            old = shipped.replace(templates.WORKER_BAN_RULE, templates.WORKER_BAN_OLD) if role == "worker" else \
                shipped.replace("person wants to see first, end with", "person wants to see first" + templates.REVIEWER_BAN_OLD
                                + ", end with")
            self.assertIn(words, old, "an earlier template said it")
            with mock.patch.object(templates, "TEMPLATES", d):
                for body in (old, old.replace("\n", "\nMy own words.\n", 1)):
                    with open(os.path.join(d, f"{role}.md"), "w") as f:
                        f.write(body)
                    got = templates.instructions(role)
                    self.assertNotIn(words, got, role)
                    self.assertIn("Ask me first:", got, "the rest kept")

    def test_ask_me_and_my_assistant_decides_still_ask_the_reviewer(self):
        for v in ("ask", "decides"):
            self.use("decides")
            self.task["brief_landing"]["ban_risk"] = v
            self.assertIn(landing.BUILT_IN, landing.prompt_words(self.store, self.task), v)
            self.assertIn(landing.BUILT_IN, " ".join(r[1] for r in landing.lines(self.store, self.task)), v)


class OnHoldCardIsThePersons(Base):
    """dmalis/shepherdr#730: an On hold task's card offers One more review round (the service runs review-more as the
    person, from no terminal), Merge anyway (accept) and Close it. Only the person's own tap counts: from an agent's
    terminal each is refused, here or sent on to another machine or a job."""

    must_fix_used = ShepherdrDecides.must_fix_used
    WHY = "the fix changes what the login page promises"

    def setUp(self):
        super().setUp()
        self.must_fix_used()
        self.decide("hold", self.WHY)
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("at", self.task.get("on_hold", {}), "On hold, and when")

    def add(self, labels, terminal):
        env = {"HC_TERMINAL_ID": "w1"} if terminal else {}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch("shepherdr_task.feedback_page.in_agent_terminal", lambda env=None: terminal):
            return commands.add_round(self.store, self.task, labels)

    def test_an_agents_terminal_cant_add_the_cards_round(self):
        for labels, terminal in (({}, True), ({"shepherdr.task": self.store.key(self.task)}, True),
                                 ({"shepherdr.role": "reviewer"}, True), ({"shepherdr.role": "helper"}, True)):
            with self.assertRaises(Fail, msg=f"{labels} {terminal}"):
                self.add(labels, terminal)
        self.assertNotIn("review_rounds_added", self.task, "no round was added")
        # nor sent on to another machine or run as a job from there, where it would pass for the person's
        with mock.patch("shepherdr_task.feedback_page.in_agent_terminal", lambda env=None: True):
            for argv in (["--detach", "review-more", "T-1"], ["--on", "mini", "review-more", "T-1"]):
                self.assertIsNotNone(overrides.refusal(argv), argv)

    def test_an_agents_merge_anyway_or_close_is_refused_too(self):
        self.assertIn("On hold", landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))

    def test_the_persons_tap_adds_it_after_the_hold(self):
        self.add({}, False)
        self.assertEqual(self.task["review_rounds_added"], 1)
        g = self.task["round_grants"][-1]
        self.assertEqual(g["by"], "person")
        self.assertGreaterEqual(g["at"], self.task["on_hold"]["at"], "its card says the round was added")

    def done(self, labels=None, **more):
        """shepherdr-task done, as the command runs it: -> its refusal's words, or None when it closed."""
        args = argparse.Namespace(id="SHEP-1", folder=None, json=False, by_agent=False, **more)
        with mock.patch("shepherdr_task.launch.caller_labels", lambda: labels or {}), \
                mock.patch("shepherdr_task.feedback_page.in_agent_terminal", lambda env=None: bool(labels)):
            try:
                commands.cmd_state(args, "done")
            except Fail as e:
                return str(e)
        return None

    def test_an_agent_never_closes_it_with_done(self):
        """review blocker 1: Close it is the person's: shepherdr-task done from an agent's terminal, the Assistant's, or
        sent on as an agent's (--by-agent), closes nothing"""
        self.task["state"] = "ready"   # handed in, On hold (ready took it; this harness checks ready's review alone)
        for labels in ({"shepherdr.role": "worker", "shepherdr.task": "SHEP-1"}, {"shepherdr.role": "coordinator"},
                       {"shepherdr.role": "reviewer"}):
            self.assertIn("Only the person closes", self.done(labels) or "", labels)
            self.assertEqual(self.task["state"], "ready", labels)
        with self.assertRaises(Fail) as e:
            commands.cmd_state(argparse.Namespace(id="SHEP-1", folder=None, json=False, by_agent=True), "done")
        self.assertIn("Only the person closes", str(e.exception), "--by-agent: an agent's, sent on")
        self.assertEqual(self.task["state"], "ready")
        # sent to another machine or run as a job from an agent's terminal, it says so there (cli.main)
        from shepherdr_task import cli, feedback_page
        sent = []
        with mock.patch.object(feedback_page, "in_agent_terminal", lambda env=None: True), \
                mock.patch.object(cli, "remote", lambda machine, argv: (sent.append(argv), 0)[1]), \
                mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "vmb", "done", "SHEP-1"]):
            try:
                cli.main()
            except SystemExit:
                pass
        self.assertTrue(sent and "--by-agent" in sent[0], sent)
        # the person's own (their card, their shell) closes it
        self.assertIsNone(self.done())
        self.assertEqual(self.task["state"], "done")

    def test_merge_anyway_accepts_only_the_commit_its_card_showed(self):
        """review blocker 4: accept --on-hold <the card's commit>: a newer hand-in since is refused, not accepted"""
        self.task["state"] = "ready"
        shown = self.task["on_hold"]["head"]
        self.assertIsNone(landing.held_moved(self.task, shown), "the card's own commit: on to the person's accept")
        self.assertIsNone(landing.held_moved(self.task, shown[:7]), "its short form too")
        new = self.commit("a newer hand-in")
        self.head()
        no = landing.held_moved(self.task, shown)
        self.assertIn(f"On hold at commit {shown[:7]}", no or "")
        self.assertIn(new[:7], no)
        self.assertEqual(landing.refused(self.store, self.task, argparse.Namespace(by_agent=False, on_hold=shown)), no,
                         "accept says it before anything merges")
        self.assertIsNotNone(landing.held_moved(self.task, "abc"), "a commit too short to name one")
        # the command itself, as the card's Merge anyway runs it: refused, nothing merged
        from shepherdr_task import cli
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["shepherdr-task", "accept", "SHEP-1", "--on-hold", shown]), \
                mock.patch("shepherdr_task.launch.caller_labels", lambda: {}), \
                mock.patch("shepherdr_task.feedback_page.in_agent_terminal", lambda env=None: False), \
                contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(), 1)
        self.assertIn(f"On hold at commit {shown[:7]}", err.getvalue())
        self.assertEqual(self.task["state"], "ready")
        self.assertFalse(self.task.get("merged") or self.task.get("accepted_at"))


class OnHoldWhyKeepsItsLines(Base):
    """review blocker 3: a hold's why keeps its own line breaks, from the Assistant's answer to what its card gets (the
    heading is its first line, the rest under it); any other answer stays one line"""

    must_fix_used = ShepherdrDecides.must_fix_used
    WHY = "Its last fix changes the refund rules,   unreviewed.\n\nThe fix rounds down.\nI recommend one more review round."
    KEPT = "Its last fix changes the refund rules, unreviewed.\nThe fix rounds down.\nI recommend one more review round."

    def test_shepherdr_task_answer_land_hold_keeps_them_to_the_task(self):
        """the Assistant's own command (shepherdr-task answer --land hold), then the policy: on_hold.why whole"""
        from shepherdr_task import asks
        self.must_fix_used()
        a = self.task["ask"]
        args = argparse.Namespace(id="SHEP-1", folder=None, json=False, wait=a["id"], text=self.WHY, land="hold",
                                  settled=False, follow_up=None, review_more=False, final_check=None)
        with mock.patch.object(asks, "open_store", lambda args, write=True, wait=None: self.store), \
                mock.patch.object(asks, "caller", lambda: {"shepherdr.role": "coordinator"}), \
                mock.patch.object(asks, "say", lambda *x, **k: None), \
                mock.patch.object(asks, "worker_of", lambda s, t: None):   # its worker: none live here, the answer kept
            asks.cmd_answer(args)
        self.assertEqual(self.policy("auto"), "ask")
        self.assertEqual(self.task["on_hold"]["why"], self.KEPT)
        self.assertEqual(landing.on_hold_line(self.task), "On hold: " + " ".join(self.KEPT.split()),
                         "its row's line, its refusals: one line, as before")

    def test_any_other_answer_stays_one_line(self):
        self.assertEqual(landing.answer_words("a  b\n\n c ", "hold"), "a b\nc")
        self.assertEqual(landing.answer_words("a  b\n c", "merge"), "a b c")
        self.assertEqual(landing.answer_words("a\nb", None), "a b", "an ordinary answer: one line, as before")


class LandedOnItsCardWithShepherdrStopped(Base):
    """#883 (VISION promise 6): with its Assistant not running, the person's pick on a landing decision's card is the
    service's task-land: `answer <task> --wait <id> --land <how> " <words>"` from no terminal. That argv, as
    service/actions.ts builds it, through shepherdr-task's own parser: the decision is kept as the person's, and the
    answer goes to the task's worker, never to the stopped Assistant."""
    must_fix_used = ShepherdrDecides.must_fix_used

    def land(self, how, words, ok=True):
        from shepherdr_task import asks, cli, feedback_page, launch, output
        told = []
        argv = ["shepherdr-task", "answer", "SHEP-1", "--wait", self.task["ask"]["id"], "--land", how, f" {words}",
                "--folder", "/srv/shep", "--json"]   # its store is this test's (open_store)
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                mock.patch.object(feedback_page, "in_agent_terminal", lambda: False), \
                mock.patch.object(launch, "caller_labels", lambda: {}), \
                mock.patch.object(asks, "open_store", lambda args, write=True, wait=None: self.store), \
                mock.patch.object(asks, "caller", lambda: {}), \
                mock.patch.object(asks, "say", lambda *x, **k: told.append(x)), \
                mock.patch.object(output, "say", lambda *x, **k: told.append(x)), \
                mock.patch.object(asks, "worker_of", lambda s, t: None):
            code = cli.main()
        self.told = told   # what it said: (args, its JSON, its words)
        if ok:
            self.assertIn(code, (0, None), out.getvalue())
        else:
            self.assertEqual(code, 1, out.getvalue())
        return out.getvalue()

    def test_a_targeted_fix_is_the_persons_with_its_words(self):
        self.must_fix_used()
        self.land("fix", "-1 off the refund: round it down")
        d = self.task["landing_decision"]
        self.assertEqual((d["answer"], d["by"], d["words"]), ("fix", "person", "-1 off the refund: round it down"))

    def test_handed_up_before_it_stopped_it_still_takes_the_persons_answer(self):
        """review round 3: its Assistant handed the decision up (shepherdr-task alert), then stopped"""
        self.must_fix_used()
        w = self.task["wait"]
        self.assertEqual(w["id"], self.task["ask"]["id"])
        w["up"] = {"at": w["first"] + 1, "what": "Merge, follow-up or one fix?", "lead": w["id"]}
        self.land("follow-up", "The stale comment in the refund rules")
        d = self.task["landing_decision"]
        self.assertEqual((d["answer"], d["by"]), ("follow_up", "person"))

    def test_the_same_pick_again_is_a_success_a_different_one_is_refused_naming_what_was_saved(self):
        """the follow-up to #883: a retry after the answer was saved (its hand-up not taken back the first time), or a
        stale card on another device. The saved choice decides: the same one is a success that sends and decides
        nothing again (the service's task-land then takes the hand-up back); another one is refused, and the
        refusal names what was saved, so a stale Merge never reports success after Hold was saved"""
        self.must_fix_used()
        w = self.task["wait"]
        w["up"] = {"at": w["first"] + 1, "what": "Merge, follow-up or one fix?", "lead": w["id"]}
        self.land("hold", "Wait for the refund rules to settle")
        d = dict(self.task["landing_decision"])
        said = list(self.task.get("said_to") or [])
        self.assertTrue(said, "the first answer went to its worker")
        # still running, Ready by now, or stopped by a usage limit: judged by what was saved, never "its wait is over"
        for state, stopped in (("running", None), ("ready", None), ("running", "limit")):
            self.task["state"], self.task["stopped_by"] = state, stopped
            self.land("hold", "")   # a retry: its words are saved already
            self.assertEqual(self.told[-1][1], {"wait": w["id"], "how": "answered", "sent": False, "already": True, "land": "hold"})
            self.assertIn("answered already with “Put it on hold”", self.told[-1][2])
            stale = json.loads(self.land("merge", "Merge", ok=False))["error"]
            self.assertIn("is answered already with “Put it on hold”, so “Merge” wasn’t saved. Nothing was sent again.", stale)
        self.assertEqual(self.task["landing_decision"], d, "nothing decided twice")
        self.assertEqual(list(self.task.get("said_to") or []), said, "nothing sent again")

    def test_merge(self):
        self.must_fix_used()
        self.land("merge", "Merge")
        self.assertEqual((self.task["landing_decision"]["answer"], self.task["landing_decision"]["by"]), ("merge", "person"))


class OldTasksAndRetiredKeys(Base):

    def test_a_task_briefed_before_keeps_its_old_path(self):
        del self.task["landing_v"]
        self.task["brief_review"] = {"on": True}
        self.assertFalse(landing.new(self.task) or landing.covers(self.task))
        self.round("Fine.\nRisky change: yes, it rewrites billing\nVerdict: must fix")
        self.assertIsNone(landing.at_ready(self.store, self.task, self.head()))
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("risk_held", self.task, "its old risk line holds it, as before")
        self.assertNotIn("landing_held", self.task)
        self.assertIsNone(landing.record(self.store, self.task, self.head()), "no landing record for it")

    def test_first_brief_stamps_a_later_one_never_does(self):
        t = {}
        landing.stamp(t, fresh=True)
        self.assertTrue(landing.new(t))
        old = {"brief_review": {"on": True}}
        landing.stamp(old, fresh=False)
        self.assertFalse(landing.new(old))

    def test_the_retired_keys_are_never_read_for_a_new_task(self):
        path = os.path.join(self.root, "settings.json")
        with open(path, "w") as f:
            json.dump({"everywhere": {"tasks": {"final_check": True, "assistant_rounds": 3}}}, f)
        from shepherdr_task import settings
        with mock.patch.object(settings, "SETTINGS", path):
            self.assertEqual(overrides.allowance(self.store, self.task), (0, None))
            self.assertEqual(review_records.final_check(self.store, self.task), (False, None))
            del self.task["landing_v"]
            self.task["brief_review"] = {"on": True}
            self.assertEqual(overrides.allowance(self.store, self.task)[0], 3, "an old task still reads its own")


class MergeAssistantDecides(Base):
    """dmalis/shepherdr#882: Merge's default, Your Assistant decides at ready. Ready takes the task; once its checks
    finish, it becomes one decision request to its Assistant with the checks' result, the review result and the proof
    (the same typed wait as When review isn't fully green: decides), and it lands only on that answer; every hold that
    is the developer's still holds. Each test here is a must-keep for layer 8 (#832)."""

    def setUp(self):
        super().setUp()
        self.settings({"merge": "decides"})   # Merge: Your Assistant decides, set (Shepherdr's default is now Prototype's: checks)

    def hand_in(self):
        """What ready keeps once it takes the task (commands.cmd_ready): Ready, the Merge it was handed in under kept."""
        self.assertIsNone(self.ready(), "ready takes it: its decision waits for its checks")
        self.policy("decides")
        if landing.merge_decides(self.store, self.task):
            self.task[landing.HANDED] = "decides"
        self.task["state"], self.task["ready_at"] = "ready", 1
        return self.task["head"]

    def checks(self, word, rows=(), missing=None):
        """The tick's read of its pull request at its head (tick.py): its checks in github.checks_state's word."""
        v = {"state": "OPEN", "headRefOid": self.task["head"], "statusCheckRollup": list(rows)}
        if word:
            self.task["pr"].update(checks=word, checks_at={"head": self.task["head"]})
        return landing.checks_done(self.store, self.task, v, word, missing)

    def merge(self, a, conclusion="SUCCESS", accept=False, v=None):
        """GitHub's merge call as Herdr makes it on its own (merge_guard.pr_merge), its pull request read at a with its
        check's conclusion (the check guard real), the seams that aren't landing's or the checks' quiet: -> whether
        GitHub was asked to merge."""
        from shepherdr_task import issue_link, merge_guard, queue_owed, triage_fix
        calls = []

        gh = github_as(lambda: v, calls)
        quiet = [(issue_link, "merge_hold"), (queue_owed, "hold"), (triage_fix, "queue_hold"),
                 (vision_hold, "merge_hold"), (landing, "write")]
        v = v or {"state": "OPEN", "headRefOid": a, "baseRefName": "main", "mergeable": "MERGEABLE",
             "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": conclusion}]}
        with contextlib.ExitStack() as stack:
            for obj, name in quiet:
                stack.enter_context(mock.patch.object(obj, name, lambda *x, **k: None))
            stack.enter_context(mock.patch("shepherdr_task.main_breaks.hold", lambda *x, **k: None))
            merge_guard.pr_merge(self.task, a, v=v, s=self.store, call=gh, accept=accept)
        return any(c[:2] == ("pr", "merge") for c in calls)

    def asked(self):
        """A green task handed in, its checks passed: its Assistant's request."""
        self.round(NONE)
        self.hand_in()
        return self.checks("passed")

    def answered(self, how, words=""):
        """Its Assistant's answer, then its worker's ready again (the answer tells it to): Ready, as cmd_ready keeps it."""
        said = self.decide(how, words)
        self.hand_in()
        return said

    def test_it_is_set_here_and_shepherdrs_default_is_checks(self):
        self.assertEqual(settings_mod.merge_value(self.store, self.task), "decides")
        self.assertEqual(settings_mod.merge_policy(self.store, self.task), "ask", "no decision yet: it waits")
        row = next(x for x in settings_mod.task_settings(self.store, self.task) if x["label"] == "Merge")
        self.assertEqual(row["value"], "decides")
        self.assertTrue(row["text"].startswith("your Assistant decides at ready"), row["text"])
        # nothing set: Shepherdr's default, Prototype's Merge, on its own when checks pass (layer 17a)
        self.settings({})
        self.assertEqual(settings_mod.merge_value(self.store, self.task), "checks")
        row = next(x for x in settings_mod.task_settings(self.store, self.task) if x["label"] == "Merge")
        self.assertEqual((row["value"], row["by"]), ("checks", None), "Herdr's default, no layer of the person's")

    def test_a_green_task_waits_for_its_checks_then_is_its_assistants_decision(self):
        from shepherdr_task import waits
        self.round(NONE)
        a = self.hand_in()
        self.assertNotIn("ask", self.task, "no decision before its checks finish")
        self.assertEqual(waits.waits_why(self.store, self.task, "ask"), landing.WAITING_FOR_CHECKS + ".")
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD, "nothing merges it meanwhile")
        self.assertFalse(self.merge(a))
        self.assertIsNone(self.checks("running"), "still running: no decision yet")
        self.assertIsNone(self.checks(None, missing="waiting"), "none yet, some coming: no decision yet")
        ask = self.checks("passed")
        self.assertEqual(self.task["state"], "running", "Working while its Assistant decides")
        self.assertEqual((ask["landing"], ask["review"]), (a, "landing"))
        self.assertEqual(ask["choices"], ["Merge", "Merge and file a follow-up", "One targeted fix", "Put it on hold"])
        for said in (f"Checks: passed on {a[:7]}", "Review: passed", "Proof: none named yet"):
            self.assertIn(said, ask["q"])
        self.task["state"] = "ready"
        self.assertIsNone(self.checks("passed"), "the same request while it is unanswered, never a second")

    def test_with_no_checks_coming_it_is_asked_at_once(self):
        self.round(NONE)
        a = self.hand_in()
        ask = self.checks(None)
        self.assertIn(f"Checks: none ran on {a[:7]}, and none are coming", ask["q"])
        # dmalis/shepherdr#1171: none ran, so it never says they finished
        self.assertIn("Merge is Your Assistant decides, and no checks run on it:", ask["q"])
        self.assertNotIn("its checks finished", ask["q"])

    def test_review_off_is_asked_too(self):
        self.commit("fixed")
        with mock.patch.object(commands, "review_limits", lambda *x: (False, 0)):
            a = self.hand_in()
            ask = self.checks("passed")
        self.assertIn("Review: off", ask["q"])
        self.assertEqual(ask["landing"], a)

    def test_a_green_task_with_review_rounds_left_is_offered_all_four(self):
        self.round(NONE)
        with mock.patch.object(commands, "review_limits", lambda *x: (True, 3)):
            self.hand_in()
            ask = self.checks("passed")
        self.assertEqual(ask["choices"], ["Merge", "Merge and file a follow-up", "One targeted fix", "Put it on hold"])

    def test_red_checks_are_its_evidence_and_fix_or_hold_is_offered(self):
        self.round(NONE)
        a = self.hand_in()
        ask = self.checks("failed", [{"name": "Check", "conclusion": "FAILURE"}, {"name": "Lint", "conclusion": "SUCCESS"}])
        self.assertEqual(ask["choices"], ["One targeted fix", "Put it on hold"])
        self.assertIn(f"its checks finished on {a[:7]}, and some failed: Check.", ask["q"])
        with self.assertRaises(Fail) as e:
            self.decide("merge")
        self.assertIn("A check failed", str(e.exception))
        self.assertIn("A check failed on its pull request: Check", self.decide("fix", "make Check pass"))

    def test_its_answer_lands_it_through_githubs_merge(self):
        ask = self.asked()
        a = ask["landing"]
        said = self.answered("merge")
        self.assertIn("merges as it is", said)
        self.assertNotIn("not reviewed", said, "a passed review is never called unreviewed")
        self.assertEqual(self.policy("decides"), "checks", "it merges once its checks pass")
        self.assertEqual(settings_mod.merge_policy(self.store, self.task), "checks", "every reader sees it merge")
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))
        self.assertTrue(self.merge(a), "its Assistant's Merge, its checks passed: GitHub merges it")
        self.assertFalse(self.merge(a, "FAILURE"), "never with a red check")
        rec = landing.record(self.store, self.task, a)
        self.assertEqual([rec["review"], rec["by"]], ["passed", "shepherdr"])

    def test_its_card_says_its_checks_when_it_answered(self):
        a = self.asked()["landing"]
        self.answered("merge")
        self.assertEqual(landing.with_decision_note(self.store, self.task, "Done."),
                         f"Done.\n- Landing decided by your Assistant: Merge on {a[:7]}; its checks then: passed")

    def test_a_follow_up_lands_it_and_files_the_finding(self):
        self.asked()
        self.answered("follow-up", "name the login's two states")
        self.assertEqual(self.policy("decides"), "checks")
        self.assertEqual([f["finding"] for f in self.task["follow_ups"]], ["name the login's two states"])

    def test_on_hold_waits_for_the_developer(self):
        a = self.asked()["landing"]
        self.answered("hold", "the price copy is the developer's call")
        self.assertEqual(self.policy("decides"), "ask")
        self.assertEqual(landing.on_hold_line(self.task), "On hold: the price copy is the developer's call")
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertIsNone(self.checks("passed"), "held: never asked again")

    def test_a_why_that_ends_in_a_period_reads_with_one(self):
        """Feedback 0742d09781: an Assistant's why that ends in its own period read 'fixes these three first..' in
        ready's words and on the hold line."""
        self.asked()
        said = self.answered("hold", "fixes these three first.")
        self.assertIn("on hold for the person: fixes these three first. Say ready again", said)
        self.assertEqual(landing.on_hold_line(self.task), "On hold: fixes these three first.")
        self.assertEqual(landing.merge_hold(self.store, self.task, self.task["head"]), landing.HELD)
        self.assertEqual(self.task["waits_why"], "On hold: fixes these three first.", "the card's wait line too")
        self.assertNotIn("..", said)

    def test_one_targeted_fix_then_a_new_decision(self):
        a = self.asked()["landing"]
        self.decide("fix", "say fixed, not done")
        self.assertIn("one targeted fix", self.ready(), "ready refuses it till the fix is made")
        b = self.commit("says fixed")
        self.hand_in()
        ask = self.checks("passed")
        self.assertEqual(ask["landing"], b)
        self.assertNotEqual(a, b)
        self.assertIn("Put it on hold", ask["choices"])
        self.assertNotIn("One targeted fix", ask["choices"], "one fix per run")

    def test_a_red_check_after_its_merge_reopens_the_decision_to_the_same_assistant(self):
        from shepherdr_task import ghnews
        a = self.asked()["landing"]
        self.answered("merge")
        merged = self.task["ask"]["id"]
        v = {"state": "OPEN", "headRefOid": a, "statusCheckRollup": [
            {"name": "Check", "conclusion": "FAILURE"}, {"name": "Lint", "conclusion": "SUCCESS"}]}
        with mock.patch.object(ghnews, "held_by_base", lambda *x: False), \
                mock.patch.object(ghnews, "resting", lambda *x: None):
            ghnews.pr_news(self.store, self.task, v, {})
        ask = self.task["ask"]
        self.assertNotEqual(ask["id"], merged, "a new decision, never the old answer standing")
        self.assertEqual(self.task["state"], "running", "back from Ready: its decision is open")
        self.assertEqual(ask["choices"], ["One targeted fix", "Put it on hold"])
        self.assertIn(f"a check failed on {a[:7]} after your decision to merge it: Check.", ask["q"])
        self.assertNotIn("news", self.task["pr"], "never straight to its worker")
        self.assertNotIn("auto_merge", self.task)
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD, "it doesn't merge meanwhile")
        self.task["state"] = "ready"
        with mock.patch.object(ghnews, "held_by_base", lambda *x: False), \
                mock.patch.object(ghnews, "resting", lambda *x: None):
            ghnews.pr_news(self.store, self.task, v, {})
        self.assertEqual(self.task["ask"]["id"], ask["id"], "the same red check read again: no new decision")

    def test_a_red_check_that_passes_on_its_rerun_offers_merge_again(self):
        self.round(NONE)
        a = self.hand_in()
        red = self.checks("failed", [{"name": "Check", "conclusion": "FAILURE"}])
        self.assertNotIn("Merge", red["choices"])
        ask = self.checks("passed")   # the same commit, its check run again: Working, its request still open
        self.assertNotEqual(ask["id"], red["id"], "asked again with the new result")
        self.assertEqual(red["outcome"]["how"], "replaced")
        self.assertIn("Merge", ask["choices"])
        self.assertIn(f"Checks: passed on {a[:7]}", ask["q"])
        self.answered("merge")
        self.assertTrue(self.merge(a), "the recovered commit merges on its Assistant's Merge")
        self.assertIsNone(self.checks("passed"), "decided: never asked again")

    def test_a_targeted_fix_with_review_rounds_left_goes_through_a_round(self):
        with mock.patch.object(commands, "review_limits", lambda *x: (True, 3)):
            self.asked()
            said = self.decide("fix", "say fixed, not done")
            self.assertIn("ask for a review round", said)
            self.assertNotIn("no review round", said)
            self.commit("says fixed")
            self.assertIn("review", self.ready().lower(), "its next ready asks for the round its words promised")
            self.reviewed()
            self.answer(self.task["review_launches"][-1], NONE)
            self.reviewed()
            b = self.hand_in()
            ask = self.checks("passed")
        self.assertEqual(ask["landing"], b)
        self.assertNotIn("One targeted fix", ask["choices"], "one fix per run")

    def test_an_answer_to_another_request_never_lands_it(self):
        # handed in under Ask the developer first, its Assistant answered When review isn't fully green (merge)
        self.settings({"merge": "ask"})
        self.round(MUST)
        self.assertIsNotNone(self.ready(), "rounds used, a must-fix left: its Assistant decides first")
        self.decide("merge")
        a = self.hand_in()
        self.settings({"merge": "decides"})   # then Merge switched to Your Assistant decides, and ready said again
        self.task["state"] = "running"
        self.hand_in()
        self.assertEqual(settings_mod.merge_policy(self.store, self.task), "ask", "that answer isn't this decision")
        self.assertFalse(self.merge(a), "never merged on it")
        ask = self.checks("passed")
        self.assertEqual(ask["landing"], a, "this decision is asked once its checks finish")
        self.answered("merge")
        self.assertTrue(self.merge(a), self.task.get("waits_why"))

    def test_checks_it_cant_read_or_still_running_open_nothing(self):
        self.round(NONE)
        self.hand_in()
        v = {"state": "OPEN", "headRefOid": self.task["head"], "statusCheckRollup": [], "checks_unknown": True}
        self.assertIsNone(landing.checks_done(self.store, self.task, v, None), "unreadable is no \"none coming\"")
        rows = [{"name": "Check", "conclusion": "FAILURE"}, {"name": "Lint", "status": "IN_PROGRESS", "conclusion": ""}]
        self.assertIsNone(self.checks("failed", rows), "one still running: not finished")
        self.assertNotIn("ask", self.task)
        self.assertEqual(self.task["state"], "ready")

    def test_ready_again_while_its_assistant_decides_keeps_the_decision_answerable(self):
        ask = self.asked()
        said = self.ready()
        self.assertIn(f"Your Assistant is deciding", said)
        self.assertIn(ask["id"], said)
        self.assertEqual(self.task["state"], "running", "Working, so its Assistant's answer is taken")
        self.assertIn("merges as it is", self.decide("merge"))

    def test_a_request_for_another_base_is_asked_again(self):
        ask = self.asked()
        ask["landing_base"] = "release"   # its pull request's base changed since it was asked
        self.assertIsNone(self.ready(), "ready takes it: that request is no longer this commit's")
        self.task["state"] = "ready"
        again = self.checks("passed")
        self.assertNotEqual(again["id"], ask["id"])
        self.assertEqual(again["landing_base"], "main")

    def test_a_task_with_no_pull_request_is_asked_at_its_hand_in(self):
        self.round(NONE)
        a = self.hand_in()
        del self.task["pr"]
        with mock.patch.object(commands, "github", lambda s: None):   # its repo has no GitHub remote
            ask = landing.local_decision(self.store, self.task)
        self.assertEqual(self.task["state"], "running")
        self.assertIn(f"Checks: none: it has no pull request on GitHub, so none run on {a[:7]}", ask["q"])
        self.assertIn("Merge", ask["choices"])
        self.assertIn(ask["id"], landing.local_asked_words(self.store, self.task, ask))
        self.answered("merge")
        self.assertEqual(settings_mod.merge_policy(self.store, self.task), "checks", "its local merge goes ahead")

    def test_a_red_checks_targeted_fix_with_rounds_left_goes_through_a_round(self):
        with mock.patch.object(commands, "review_limits", lambda *x: (True, 3)):
            self.round(NONE)
            self.hand_in()
            ask = self.checks("failed", [{"name": "Check", "conclusion": "FAILURE"}])
            self.assertIn("through a review round", ask["q"])
            said = self.decide("fix", "make Check pass")
            self.assertIn("ask for a review round", said)
            self.commit("Check passes")
            self.assertIn("review", self.ready().lower(), "ready's gate agrees with its words")

    def test_its_merge_reads_its_checks_again_at_the_merge(self):
        a = self.asked()["landing"]
        self.answered("merge")
        pr = {"state": "OPEN", "headRefOid": a, "baseRefName": "main", "mergeable": "MERGEABLE"}
        unread = {**pr, "statusCheckRollup": [], "checks_unknown": True}
        self.assertFalse(self.merge(a, v=unread), "checks it can't read never count as green")
        self.assertEqual(self.task["waits_why"], landing.CHECKS_UNREAD + ".")
        running = {**pr, "statusCheckRollup": [{"name": "Check", "conclusion": "SUCCESS"},
                                                {"name": "Lint", "status": "IN_PROGRESS", "conclusion": ""}]}
        self.assertFalse(self.merge(a, v=running), "one still running: not yet")
        self.assertFalse(self.merge(a, v={**pr, "statusCheckRollup": []}), "decided on passed, none read now")
        self.assertTrue(self.merge(a), "read green again: it merges")

    def test_decided_on_none_coming_a_check_that_comes_must_pass(self):
        self.round(NONE)
        a = self.hand_in()
        self.checks(None)
        self.answered("merge")
        pr = {"state": "OPEN", "headRefOid": a, "baseRefName": "main", "mergeable": "MERGEABLE"}
        self.assertTrue(self.merge(a, v={**pr, "statusCheckRollup": []}), "none came: it merges")
        self.assertFalse(self.merge(a, "FAILURE"))

    def test_its_decision_is_answered_while_it_is_ready(self):
        from shepherdr_task import asks
        ask = self.asked()
        self.task["state"] = "ready"   # a ready that went through while it was open (the reviewer's reproduction)
        args = argparse.Namespace(id="SHEP-1", folder=None, json=False, wait=ask["id"], text="", land="merge",
                                  settled=False, follow_up=None, review_more=False, final_check=None)
        with mock.patch.object(asks, "open_store", lambda args, write=True, wait=None: self.store), \
                mock.patch.object(asks, "caller", lambda: {"shepherdr.role": "coordinator"}), \
                mock.patch.object(asks, "say", lambda *x, **k: None), \
                mock.patch.object(asks, "worker_of", lambda s, t: None):
            asks.cmd_answer(args)
        self.assertEqual(landing.decision(self.store, self.task, ask["landing"])["answer"], "merge")
        self.task["ask"] = {"id": "other", "landing": ask["landing"]}
        args.wait = "stale"
        with mock.patch.object(asks, "open_store", lambda args, write=True, wait=None: self.store), \
                mock.patch.object(asks, "caller", lambda: {"shepherdr.role": "coordinator"}), \
                self.assertRaises(Fail):
            asks.cmd_answer(args)   # a wait that isn't its open request: a Ready task still answers nothing

    def test_a_red_check_after_a_hold_is_never_asked_again(self):
        a = self.asked()["landing"]
        self.answered("hold", "the developer's call")
        held = self.task["ask"]["id"]
        self.assertFalse(landing.red_reopen(self.store, self.task, a, [{"name": "Check"}]))
        self.assertEqual((self.task["state"], self.task["ask"]["id"]), ("ready", held))

    def test_the_developers_holds_still_hold(self):
        # Ask me first for: an item its reviewer names is the developer's, never asked of the Assistant
        self.use("decides", ["billing"])
        self.round(BILLING)
        a = self.hand_in()
        self.assertIsNone(self.checks("passed"))
        self.assertNotIn("ask", self.task)
        self.assertEqual(self.policy("decides"), "ask")
        self.assertIn(landing.ASKED, self.task["landing_held"]["why"])
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)

    def test_proof_and_the_vision_file_still_hold_after_its_merge(self):
        self.asked()
        self.answered("merge")
        self.proof = True   # Proof asked for, none yet
        self.assertEqual(self.policy("decides"), "ask")
        self.proof, self.vision = None, True
        self.assertEqual(self.policy("decides"), "ask")

    def test_ask_the_developer_first_is_never_asked_of_the_assistant(self):
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.hand_in()
        self.assertIsNone(self.checks("passed"))
        self.assertNotIn("ask", self.task)
        self.assertEqual(self.policy("ask"), "ask")
        self.assertIn(landing.MERGE_ASK, landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))
        self.assertIn("Ask the developer first", landing.MERGE_ASK)
        self.assertIsNone(landing.merge_hold(self.store, self.task, a, accept=True), "their Accept merges it")

    def test_a_task_ready_before_the_switch_waits_for_the_developers_accept(self):
        self.settings({"merge": "checks"})
        self.round(NONE)
        a = self.hand_in()
        self.assertNotIn(landing.HANDED, self.task)
        self.settings({"merge": "decides"})   # Merge switched to Your Assistant decides after it was handed in
        self.assertIsNone(self.checks("passed"), "no decision nothing asked for")
        self.assertNotIn("ask", self.task)
        self.assertEqual(settings_mod.merge_policy(self.store, self.task), "ask")
        self.assertFalse(self.merge(a), "its checks passed: still never merged without them, as ready said")
        self.assertEqual(self.task["waits_why"], landing.SWITCHED + ".")
        self.assertIn(landing.MERGE_ASK, landing.refused(self.store, self.task, argparse.Namespace(by_agent=True)))
        self.assertTrue(self.merge(a, accept=True), "the developer's Accept merges it")


class LandingDecisionStaysAnswerable(Base):
    """dmalis/shepherdr#882's follow-up: the open landing decision stays answerable until it is answered, withdrawn or
    replaced; a check hold at the merge waits and retries. MergeAssistantDecides' helpers reused as class attributes,
    never subclassed, so its own tests don't run twice. Each test here is a must-keep for layer 8 (#832)."""
    _m = MergeAssistantDecides
    hand_in, checks, asked, answered, merge = _m.hand_in, _m.checks, _m.asked, _m.answered, _m.merge
    del _m

    def setUp(self):
        super().setUp()
        self.settings({"merge": "decides"})   # Merge: Your Assistant decides, set
        from shepherdr_task import agents
        live = mock.patch.object(agents, "live_agents", lambda key: [])   # its agents, as hc would list them
        live.start()
        self.addCleanup(live.stop)

    def track(self, v, wrote=False):
        """The news pass's wait tracking (news.news_pass -> wait_record.track) between the request and its answer."""
        from shepherdr_task import wait_record
        wait_record.track(self.task, v, [], wrote=lambda at: wrote, asked=lambda: False)

    def land(self, wid, how="merge"):
        """Its Assistant's `shepherdr-task answer <task> --wait <wid> --land <how>` (asks.cmd_answer), from its terminal."""
        from shepherdr_task import asks
        args = argparse.Namespace(id="SHEP-1", folder=None, json=False, wait=wid, text="", land=how, settled=False,
                                  follow_up=None, review_more=False, final_check=None)
        with mock.patch.object(asks, "open_store", lambda args, write=True, wait=None: self.store), \
                mock.patch.object(asks, "caller", lambda: {"shepherdr.role": "coordinator"}), \
                mock.patch.object(asks, "say", lambda *x, **k: None), \
                mock.patch.object(asks, "worker_of", lambda s, t: None):
            asks.cmd_answer(args)

    def scheduler(self, rows=(), unknown=False, auto="checks", at=None):
        """One pass of the scheduler (tick.tick_turn) over this Ready task, Merge on its own once checks pass, its pull
        request read with rows as its checks (unknown: GitHub couldn't list them); auto: its auto_merge (None: as it is). The seams that aren't landing's,
        the merge's or the checks' are quiet. at: the commit GitHub shows (else its head). -> (whether GitHub was asked
        to merge it, what went to its worker)."""
        from shepherdr_task import (after_merge, cutoff, issue_link, merge_gate, merge_guard, queue_owed, tick,
                                    triage_fix)
        calls, told = [], []

        gh = github_as(lambda: v, calls)
        v = {"state": "OPEN", "headRefOid": at or self.task["head"], "baseRefName": "main", "mergeable": "MERGEABLE",
             "mergeStateStatus": "CLEAN", "statusCheckRollup": list(rows), **({"checks_unknown": True} if unknown else {})}
        self.task.update(auto_merge=auto) if auto else None
        quiet = [(issue_link, "merge_hold", None), (queue_owed, "hold", None), (triage_fix, "queue_hold", None),
                 (triage_fix, "merge_hold", None), (vision_hold, "merge_hold", None), (landing, "write", None),
                 (after_merge, "unstick", None), (tick, "back_pass", None), (tick, "due_pass", None),
                 (tick, "facts", lambda s, t, report: t.update(_pr_fresh=True)),   # its read: fresh, nothing wrong
                 (tick, "merge_failed", lambda s, t, why, args=None: told.append(why) or "w1"),
                 (merge_gate, "pr_view", lambda t: v), (merge_gate, "gh", gh), (merge_gate, "merge_method", lambda r: "--squash"),
                 (merge_gate, "expected_checks", lambda *x: None), (merge_guard, "read", lambda s, t, v: v),
                 (cutoff, "read", lambda s, t, v, **k: v)]
        with contextlib.ExitStack() as stack:
            for obj, name, value in quiet:
                stack.enter_context(mock.patch.object(obj, name, value or (lambda *x, **k: None)))
            stack.enter_context(mock.patch("shepherdr_task.main_breaks.hold", lambda *x, **k: None))
            tick.tick_turn(self.store, {"done": [], "started": [], "attention": []})
        return any(c[:2] == ("pr", "merge") for c in calls), told

    def test_a_ready_decision_stays_answerable_through_the_next_pass(self):
        from shepherdr_task import wait_record
        ask = self.asked()
        self.task["state"] = "ready"   # a ready that went through while it was open (the reviewer's reproduction)
        self.track({"status": "ready", "needs": None, "why": None})
        self.assertNotIn("outcome", ask, "the pass between the request and its answer never closes it")
        self.assertEqual(wait_record.open_wait(self.task)["id"], ask["id"])
        self.land(ask["id"])
        self.assertEqual(landing.decision(self.store, self.task, ask["landing"])["answer"], "merge")

    def test_the_task_ending_ends_it(self):
        from shepherdr_task import wait_record
        ask = self.asked()
        self.task["state"] = "done"
        self.track({"status": "ready", "needs": None, "why": None})
        self.assertTrue(ask.get("outcome"), "a done task's request is over")
        self.assertIsNone(wait_record.open_ask(self.task))
        self.assertFalse(landing.ready_answerable(self.store, self.task, ask["id"]))

    def test_working_or_ready_it_is_the_same_wait_whatever_is_written_to_its_worker(self):
        from shepherdr_task import wait_record
        ask = self.asked()
        self.track({"status": "needs", "needs": "reply", "why": landing.DECIDING}, wrote=True)   # a plain-chat word
        self.track({"status": "working", "needs": None, "why": None}, wrote=True)
        self.task["state"] = "ready"
        self.track({"status": "ready", "needs": None, "why": None}, wrote=True)
        self.task["state"] = "running"
        self.track({"status": "needs", "needs": "reply", "why": landing.DECIDING}, wrote=True)
        self.assertNotIn("outcome", ask)
        self.assertEqual(wait_record.open_wait(self.task)["id"], ask["id"], "one wait, never a second")
        self.land(ask["id"])
        self.assertEqual(landing.decision(self.store, self.task, ask["landing"])["answer"], "merge")

    def test_a_base_change_while_working_withdraws_the_stale_request_and_asks_again(self):
        ask = self.asked()
        self.assertEqual(self.task["state"], "running")
        self.task["pr"]["base"] = "release"   # its pull request moved to another base while its Assistant decides
        again = self.checks("passed")   # the tick's read of it, Working
        self.assertEqual(ask["outcome"]["how"], "withdrawn", "the stale request never stays open")
        self.assertEqual((again["landing"], again["landing_base"]), (ask["landing"], "release"))
        self.assertNotEqual(again["id"], ask["id"])
        with self.assertRaises(Fail):
            self.land(ask["id"])
        self.land(again["id"])
        self.assertEqual(landing.decision(self.store, self.task, again["landing"])["answer"], "merge")

    def test_a_pull_request_retargeted_on_github_waits_for_the_developers_accept(self):
        from shepherdr_task import ask_closed
        ask = self.asked()
        a = ask["landing"]
        v = {"state": "OPEN", "headRefOid": a, "baseRefName": "release", "mergeable": "MERGEABLE",
             "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        self.task["pr"].update(checks="passed", checks_at={"head": a})
        # the tick's read: GitHub shows it merging into release now, while its Assistant decides it for main
        self.assertIsNone(landing.checks_done(self.store, self.task, v, "passed"), "its Assistant isn't asked again")
        self.assertEqual(ask["outcome"]["how"], "retargeted", "the request for main is withdrawn")
        with self.assertRaises(Fail):
            self.land(ask["id"])
        told = ask_closed.assistant_line(self.store, self.task, self.task["ask_closed"][-1])
        self.assertIn("a release, so it waits for the developer's Accept", told)
        self.assertEqual(self.task["state"], "ready", "Ready for the developer's Accept, on its own")
        self.assertIsNone(landing.checks_done(self.store, self.task, v, "passed"), "nor on a later pass, Ready")
        self.assertEqual(self.task["ask"]["id"], ask["id"], "no new request")
        self.assertFalse(self.merge(a, v=v), "its Assistant's Merge never lands a release")
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now release).")
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD, "held before GitHub is read too")
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now release).", "the developer's, said so")

    def accept(self, v, commit=None, into=None, merge=(True, "", ""), now=None, card=False, opened=None, head=None,
               red_main=None, base_hold=None, on_hold=None, on_hold_at=None, chat_yes=None, by_agent=False):
        """The developer's own Accept on the task's card (merge_gate.cmd_accept from their own shell), its pull request
        read as v; the seams that aren't landing's, the merge's or the checks' quiet. commit, into: the head and the
        branch the card showed (its Accept sends them); merge: GitHub's answer to the merge call; now: the pull request
        as GitHub shows it right before that call (else v); card: sent from the app's card (service/actions.ts);
        opened: called at each open of the task list; head: a vision hold's pair's head (--head); red_main: the commit a
        red base's Accept offered (--red-main); base_hold: main_breaks.hold as it answers (else nothing holds); on_hold:
        the commit an On hold card showed held (--on-hold), on_hold_at: when that hold was placed (--on-hold-at);
        chat_yes: the developer's chat message it names (--chat-yes), by_agent: run from an agent's terminal. ->
        whether GitHub was asked to merge it."""
        from shepherdr_task import (cutoff, feedback_page, issue_link, launch, merge_gate, merge_guard, queue_owed,
                                    triage_fix)
        calls = []

        gh = github_as(lambda: now or v, calls, merge)
        args = argparse.Namespace(id="SHEP-1", folder=None, json=False, head=head, base=None, on_hold=on_hold,
                                  on_hold_at=on_hold_at, by_agent=by_agent, commit=commit, into=into, card=card, red_main=red_main,
                                  chat_yes=chat_yes)
        quiet = [(issue_link, "merge_hold", None), (queue_owed, "hold", None), (triage_fix, "queue_hold", None),
                 (triage_fix, "merge_hold", None), (vision_hold, "merge_hold", None), (vision_hold, "refused", None),
                 (vision_hold, "offer", None), (landing, "_put", lambda *x, **k: (None, False)),
                 (launch, "caller_labels", lambda: {}),
                 (feedback_page, "in_agent_terminal", lambda *a: False),
                 (merge_gate, "open_store", lambda args, **k: (opened and opened(), contextlib.nullcontext(self.store))[1]),
                 (merge_gate, "live_agents", lambda key: []), (merge_gate, "say", None),
                 (merge_gate, "finish", lambda s, t, **k: t.update(state="done")),
                 (merge_gate, "pr_view", lambda t: v), (merge_gate, "gh", gh), (merge_gate, "merge_method", lambda r: "--squash"),
                 (merge_gate, "expected_checks", lambda *x: None), (merge_guard, "read", lambda s, t, v: v),
                 (cutoff, "read", lambda s, t, v, **k: v)]
        with contextlib.ExitStack() as stack:
            for obj, name, value in quiet:
                stack.enter_context(mock.patch.object(obj, name, value or (lambda *x, **k: None)))
            stack.enter_context(mock.patch("shepherdr_task.main_breaks.hold", base_hold or (lambda *x, **k: None)))
            stack.enter_context(contextlib.suppress(SystemExit))   # a hold says why and exits 1, as at their shell
            merge_gate.cmd_accept(args)
        return any(c[:2] == ("pr", "merge") for c in calls)

    def retargeted_is_the_developers(self, ask):
        """The tick's read of a Working task's pull request, GitHub showing it into release while its Assistant decides it
        for main: Ready for the developer's Accept, which lands it there, and only there."""
        from shepherdr_task import wait_record
        a = ask["landing"]
        self.assertEqual(self.task["state"], "running", "Working while its Assistant decides")
        v = {"state": "OPEN", "headRefOid": a, "baseRefName": "release", "mergeable": "MERGEABLE",
             "mergeStateStatus": "CLEAN",
             "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        self.task["pr"].update(checks="passed", checks_at={"head": a})
        self.assertIsNone(landing.checks_done(self.store, self.task, v, "passed"))
        self.assertEqual(ask["outcome"]["how"], "retargeted")
        self.assertIsNone(wait_record.open_ask(self.task))
        self.assertEqual(self.task["state"], "ready", "its card is up: Accept is the developer's to give")
        self.assertNotIn("review_out", self.task)
        self.assertNotEqual((self.task.get("progress") or {}).get("text"), landing.DECIDING, "nothing decides it now")
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now release).", "its card says why")
        self.assertFalse(self.merge(a, v=v), "Herdr's own merge never lands it")
        self.assertIsNone(landing.checks_done(self.store, self.task, v, "passed"), "nothing asked on the next pass")
        self.assertEqual(self.task["state"], "ready")
        # GitHub shows its own base again by the Accept's merge: an Accept for release never merges into main either
        self.assertFalse(self.accept({**v, "baseRefName": "main"}), "an Accept for release never merges into main")
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (release, now main).", "its card says so")
        self.assertEqual(self.task["state"], "ready", "a hold, never a failure sent to its worker")
        self.assertNotIn("merge_failed", self.task)
        # the tick reads it retargeted again, to staging: its card says staging, and that card's Accept lands it there
        staging = {**v, "baseRefName": "staging"}
        self.assertIsNone(landing.checks_done(self.store, self.task, staging, "passed"))
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now staging).")
        self.assertFalse(self.accept(v), "an Accept of the staging card never merges into release")
        self.assertIn("now release", self.task["waits_why"])
        self.assertIsNone(landing.checks_done(self.store, self.task, staging, "passed"))
        # the head too: GitHub at another commit than the card's by the Accept's merge holds, its branch the same
        self.assertFalse(self.accept({**staging, "headRefOid": "c" * 40}), "an Accept of a never merges another commit")
        self.assertTrue(self.task["waits_why"].startswith(landing.MOVED + ": your Accept was for "), self.task["waits_why"])
        self.assertNotIn("landing_accepted", self.task)
        self.assertNotIn("merge_failed", self.task)
        self.assertTrue(self.accept(staging), "the developer's Accept lands it, into the branch its card shows")
        self.assertEqual(bound(self.task), {"head": a, "base": "staging"})
        self.assertEqual(self.task["landings"][-1]["base"], "staging", "its landing record says where it landed")

    def test_a_retargeted_pull_request_goes_to_the_developer_whose_accept_lands_it(self):
        self.retargeted_is_the_developers(self.asked())

    def test_any_730_hold_s_card_accept_lands_into_the_branch_it_shows(self):
        """#730's hold with no request withdrawn: the developer's first Accept was for main, so GitHub's release holds it
        and the card says release; that card's Accept lands it there (on main before, it was bound to main for ever)."""
        self.round(NONE)
        a = self.hand_in()
        v = {"state": "OPEN", "headRefOid": a, "baseRefName": "release", "mergeable": "MERGEABLE",
             "mergeStateStatus": "CLEAN",
             "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        self.task["pr"].update(checks="passed", checks_at={"head": a})
        self.assertFalse(self.accept(v), "an Accept given for main never merges into release")
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now release).")
        self.assertEqual(self.task["state"], "ready")
        self.assertTrue(self.accept(v), "the card's Accept lands it into the branch it shows")
        self.assertEqual(self.task["landings"][-1]["base"], "release")

    def test_an_accept_on_its_own_base_never_merges_another_commit(self):
        """The Accept's head is compared with GitHub's in every case, its destination its own base too: the card's Accept
        of a never merges c; the card then says so."""
        self.round(NONE)
        a = self.hand_in()
        v = {"state": "OPEN", "headRefOid": "c" * 40, "baseRefName": "main", "mergeable": "MERGEABLE",
             "mergeStateStatus": "CLEAN",
             "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        self.task["pr"].update(checks="passed", checks_at={"head": "c" * 40})
        self.assertFalse(self.accept(v), "an Accept of a never merges c")
        self.assertTrue(self.task["waits_why"].startswith(landing.MOVED + ": your Accept was for "), self.task["waits_why"])
        self.assertEqual((self.task["state"], self.task.get("merge_failed")), ("ready", None))
        self.assertTrue(self.accept({**v, "headRefOid": a}), "at the card's commit, it lands")

    def test_a_retargeted_review_request_goes_to_the_developer_too(self):
        self.settings({"merge": "checks"})   # Merge on its own; When review isn't fully green: Your Assistant decides
        self.round(MUST)
        self.ready()
        self.assertTrue(self.task.get("review_out"), "ready refused: its Assistant decides first")
        self.retargeted_is_the_developers(self.task["ask"])

    def test_a_review_request_withdrawn_is_asked_again_through_its_own_route(self):
        self.settings({"merge": "checks"})   # Merge on its own; When review isn't fully green: Your Assistant decides
        self.round(MUST)
        self.assertIn("so Shepherdr decides before ready takes it", self.ready())
        ask = self.task["ask"]
        self.assertNotIn("landing_merge", ask)
        self.task["pr"]["base"] = "release"   # its base moved while its Assistant decides
        self.assertIsNone(self.checks("passed"), "Merge's route asks nothing: it isn't Your Assistant decides")
        self.assertEqual(ask["outcome"]["how"], "withdrawn")
        again = self.task["ask"]
        self.assertNotEqual(again["id"], ask["id"], "asked again at once, as ready asked it")
        self.assertEqual((again["landing"], again["landing_base"], again.get("outcome")), (ask["landing"], "release", None))
        self.land(again["id"])
        self.assertEqual(landing.decision(self.store, self.task, again["landing"])["answer"], "merge")

    def test_a_new_commit_withdraws_the_old_request_and_its_checks_open_the_new_one(self):
        ask = self.asked()
        b = self.commit("says fixed, not done")
        self.hand_in()
        self.assertIsNone(self.checks("running"), "its new checks still run: nothing asked yet")
        self.assertEqual(ask["outcome"]["how"], "withdrawn", "the old commit's request is over")
        again = self.checks("passed")
        self.assertEqual(again["landing"], b)
        self.land(again["id"])
        self.assertEqual(landing.decision(self.store, self.task, b)["answer"], "merge")

    def test_a_tests_only_commit_is_a_new_merge_request_too(self):
        """Merge's request says its commit's checks: one that only adds a test is asked again once its own checks
        finish, never carried over (When review isn't fully green's is: AskedOnce)."""
        ask = self.asked()
        os.makedirs(os.path.join(self.wt, "tests"), exist_ok=True)
        with open(os.path.join(self.wt, "tests", "login.test.js"), "w") as f:
            f.write("the test\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", "the test")
        b = self.hand_in()
        self.assertIsNone(self.checks("running"), "its new checks still run: nothing asked yet")
        self.assertEqual(ask["outcome"]["how"], "withdrawn", "the old commit's request is over")
        with self.assertRaises(Fail):
            self.land(ask["id"])
        again = self.checks("passed")
        self.assertEqual((again["landing"], again["checks_word"]), (b, "passed"))
        self.land(again["id"])
        self.assertEqual(landing.decision(self.store, self.task, b)["answer"], "merge")

    def test_checks_it_cant_read_or_still_running_wait_and_retry_at_the_merge(self):
        a = self.asked()["landing"]
        self.answered("merge")
        merged, told = self.scheduler([{"name": "Check", "conclusion": "SUCCESS"}], unknown=True)
        self.assertEqual((merged, told, self.task["state"]), (False, [], "ready"), "never back to its worker")
        self.assertTrue(self.task["waits_why"].startswith("Waiting for checks"), self.task["waits_why"])
        from shepherdr_task.agents import ready_wait
        self.assertEqual(ready_wait(self.task, []), landing.CHECKS_UNREAD + ".", "its row says it, Merging on its own")
        merged, told = self.scheduler([{"name": "Check", "conclusion": "SUCCESS"},
                                       {"name": "Lint", "status": "IN_PROGRESS", "conclusion": ""}])
        self.assertEqual((merged, told, self.task["state"]), (False, [], "ready"), "one still running: it waits")
        merged, told = self.scheduler([{"name": "Check", "conclusion": "SUCCESS"}])
        self.assertEqual((merged, told), (True, []), "settled green: the next pass merges it")
        self.assertEqual(landing.record(self.store, self.task, a)["by"], "shepherdr")

    def test_the_merge_guard_says_waiting_for_checks_for_each_unsettled_read(self):
        a = self.asked()["landing"]
        self.answered("merge")
        pr = {"state": "OPEN", "headRefOid": a, "baseRefName": "main", "mergeable": "MERGEABLE"}
        from shepherdr_task import merge_gate
        for v in ({**pr, "statusCheckRollup": [], "checks_unknown": True},
                  {**pr, "all_checks": [{"name": "Lint", "status": "IN_PROGRESS", "conclusion": ""}],
                   "statusCheckRollup": [{"name": "Check", "conclusion": "SUCCESS"}]},
                  {**pr, "statusCheckRollup": []}):
            self.task.pop("waits_why", None)
            self.assertFalse(self.merge(a, v=v))
            self.assertTrue(self.task["waits_why"].startswith("Waiting for checks"), self.task["waits_why"])
            self.assertTrue(merge_gate.merge_waits(self.task["waits_why"]), "a wait the merge tries again")
        self.assertFalse(merge_gate.merge_waits(landing.CHECKS_NOT_GREEN.format(word="failed") + "."), "red: a failure")

    def test_only_a_red_check_at_the_merge_goes_to_its_worker(self):
        self.asked()
        self.answered("merge")
        merged, told = self.scheduler([{"name": "Check", "conclusion": "SUCCESS"}, {"name": "Lint", "conclusion": "FAILURE"}])
        self.assertFalse(merged)
        self.assertEqual(len(told), 1, "a red check is its worker's fix, as before")


class OneApprovalRecord(Base):
    """One approval record decides what a merge lands (dmalis/shepherdr#882, Codex's check of the landing decision fix):
    the head and the branch a Ready card shows (landing.card) are what its words say, what its Accept sends and binds
    to, and what GitHub's merge call is checked against. LandingDecisionStaysAnswerable's helpers reused as class
    attributes, never subclassed. Each test is a must-keep for layer 8 (#832)."""
    _l = LandingDecisionStaysAnswerable
    hand_in, checks, asked, answered, merge = _l.hand_in, _l.checks, _l.asked, _l.answered, _l.merge
    land, scheduler, accept, track = _l.land, _l.scheduler, _l.accept, _l.track
    del _l

    def setUp(self):
        super().setUp()
        self.rounds = 2   # a fix after a failed merge gets its own round
        self.settings({"merge": "decides"})   # Merge: Your Assistant decides, set
        from shepherdr_task import agents
        live = mock.patch.object(agents, "live_agents", lambda key: [])
        live.start()
        self.addCleanup(live.stop)

    def view(self, head, into="main"):
        return {"state": "OPEN", "headRefOid": head, "baseRefName": into, "mergeable": "MERGEABLE",
                "mergeStateStatus": "CLEAN",
                "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}

    def staging_card(self):
        """A pull request GitHub shows into staging while its Assistant decides it for main: Ready for the developer's
        Accept, its card showing staging. -> (its commit, GitHub's view)."""
        a = self.asked()["landing"]
        v = self.view(a, "staging")
        self.task["pr"].update(checks="passed", checks_at={"head": a})
        self.assertIsNone(landing.checks_done(self.store, self.task, v, "passed"))
        self.assertEqual(self.task["state"], "ready")
        return a, v

    def handed_in(self, merge):
        """ready takes the commit under Merge `merge` (commands.cmd_ready): Ready. -> its commit."""
        self.assertIsNone(self.ready())
        self.policy(merge)
        self.task["state"], self.task["ready_at"] = "ready", 1
        return self.task["head"]

    def refused_merge(self, a):
        """The developer's Accept of a, GitHub refusing its merge (a conflict): back to its worker (merge_gate.merge_failed,
        its worker told). -> whether GitHub was asked to merge it."""
        from shepherdr_task import merge_gate, merge_wait
        # a real conflict: its head doesn't merge cleanly here either, so it isn't #1146's wait for GitHub to catch up
        with mock.patch.object(merge_gate, "tell", lambda s, t, msg, args=None: ("w1", False)), \
                mock.patch.object(merge_wait, "merges_here", lambda s, t, head: False):
            return self.accept(self.view(a), commit=a, into="main",
                               merge=(False, "", "Pull request is not mergeable: the merge commit cannot be cleanly created"))

    def test_after_a_head_mismatch_the_card_says_the_branch_its_accept_lands_in(self):
        a, staging = self.staging_card()
        self.assertEqual(landing.card(self.task), {"head": a, "into": "staging"})
        # GitHub at another commit by the Accept's merge: held, its words about the commit, its card still staging
        self.assertFalse(self.accept({**staging, "headRefOid": "c" * 40}))
        self.assertTrue(self.task["waits_why"].startswith(landing.MOVED + ": your Accept was for "), self.task["waits_why"])
        card = landing.card(self.task)
        self.assertEqual(card, {"head": a, "into": "staging"}, "the card's words and its Accept: one record")
        # what the app shows is that record as the list keeps it, never worked out again from the task's fields
        landing.keep_cards(self.store.data["tasks"])
        self.assertEqual(self.task[landing.CARD], card)
        self.assertTrue(self.accept(staging, commit=a, into="staging"), "that card's Accept lands it")
        self.assertEqual(self.task["landings"][-1]["base"], "staging", "into the branch the card said")

    def test_the_record_is_kept_while_its_pull_request_can_merge(self):
        self.round(NONE)
        w = self.head()
        landing.keep_cards(self.store.data["tasks"])
        self.assertEqual(self.task[landing.CARD], {"head": w, "into": "main"}, "always the commit it is at now")
        a = self.hand_in()
        landing.keep_cards(self.store.data["tasks"])
        self.assertEqual(self.task[landing.CARD], {"head": a, "into": "main"})
        self.task["merged"] = True
        landing.keep_cards(self.store.data["tasks"])
        self.assertNotIn(landing.CARD, self.task, "merged: nothing left to accept")

    def test_a_failed_accept_of_one_commit_never_holds_a_later_commit_its_policy_merges(self):
        self.settings({"merge": "checks"})   # Merge: on its own when checks pass
        self.round(NONE)
        a = self.handed_in("checks")
        # the developer's Accept of a: GitHub refuses the merge (a conflict), so it goes back to its worker
        self.assertTrue(self.refused_merge(a))
        self.assertEqual(self.task["state"], "running", "back to its worker to fix")
        b = self.round(NONE, "the conflict resolved")
        self.assertEqual(self.handed_in("checks"), b)
        # b's own policy (review passed, Merge on its own once checks pass) decides it: a's Accept speaks only for a
        merged, told = self.scheduler([{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}])
        self.assertEqual((merged, told), (True, []), self.task.get("waits_why"))
        self.assertEqual(landing.record(self.store, self.task, b)["by"], "shepherdr", "nobody accepted b")

    def test_a_failed_accept_never_lets_a_later_commit_through_a_policy_that_waits(self):
        """The other side: a's Accept is no yes for b either, when b's own policy waits for the developer: ready's hand-in
        (hand_in.finalize) never carries a's ask over to b, and the scheduler never merges b. A task started before the
        landing policy too."""
        for older in (False, True):
            with self.subTest(older=older):
                self.setUp()
                self.settings({"merge": "ask"})   # Merge: Ask the developer first
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                self.assertTrue(self.refused_merge(a))
                self.assertTrue(self.task.get("merge_asked"), "a's Accept asked for a merge")
                b = self.round(NONE, "the conflict resolved")
                self.assertIsNone(self.ready())
                said = self.finalized()
                self.assertNotIn("already asked to merge it", said)
                self.assertNotIn("auto_merge", self.task)
                self.assertNotIn("merge_asked", self.task, "a's ask expired with b's hand-in")
                self.assertFalse(landing.accepted(self.task, b), "a's Accept is not b's")
                self.assertEqual(landing.card(self.task), {"head": b, "into": "main"}, "its card asks again, for b")
                self.assertEqual(self.task["waits_why"], f"Waits for you to merge it: your Accept was for commit {a[:7]} "
                                                         f"into main, and it is commit {b[:7]} into main now.")
                self.assertEqual(self.scheduler([{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}],
                                                auto=None), (False, []), "b waits for its own Accept")

    def finalized(self):
        """ready's hand-in (hand_in.finalize, as commands.cmd_ready ends it), its pull request #7 already open: its words."""
        from shepherdr_task import github, hand_in, merge_guard, rebased_push
        with contextlib.ExitStack() as stack:
            for obj, name, value in ((hand_in, "github", lambda s: "o/r"), (hand_in, "pr_open", lambda s, t, repo, summary=None: t["pr"]),
                                     (github, "pr_push", lambda *a: None), (github, "gh", lambda *a, **k: (True, "", "")),
                                     (rebased_push, "RETRY_S", 0), (merge_guard, "edited", lambda t: None)):
                stack.enter_context(mock.patch.object(obj, name, value))
            return hand_in.finalize(self.store, self.task)

    def test_a_stale_cards_accept_is_refused_and_asks_again_with_the_card_now(self):
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        b = self.round(NONE, "one more fix")
        self.handed_in("ask")
        # a page still showing a's card: its Accept is for a, so nothing is accepted
        with self.assertRaises(Fail) as e:
            self.accept(self.view(b), commit=a, into="main")
        self.assertIn(f"Its card showed commit {a[:7]} into main", str(e.exception))
        self.assertIn(f"commit {b[:7]} into main now", str(e.exception))
        self.assertIn("Look at its card again", str(e.exception))
        self.assertNotIn("landing_accepted", self.task)
        self.assertEqual(self.task["state"], "ready", "still Ready, its card current")
        self.assertTrue(self.accept(self.view(b), commit=b, into="main"), "the card now: accepted and merged")
        self.assertEqual(self.task["landings"][-1]["head"], b)

    def test_a_stale_cards_destination_is_refused_too(self):
        a, staging = self.staging_card()
        with self.assertRaises(Fail) as e:
            self.accept(staging, commit=a, into="main")   # a page from before the retarget: "Merge into main"
        self.assertIn("into staging now", str(e.exception))
        self.assertNotIn("landing_accepted", self.task)
        with self.assertRaises(Fail):
            self.accept(staging, commit="d" * 40, into="staging")
        self.assertTrue(self.accept(staging, commit=a, into="staging"))

    def test_an_accept_from_the_persons_shell_binds_to_the_card_now(self):
        """The command line names no card: it accepts the record shown now, as before."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertTrue(self.accept(self.view(a)))
        self.assertEqual(bound(self.task), {"head": a, "base": "main"})

    def test_an_accept_from_the_app_names_its_card_or_accepts_nothing(self):
        """An old tab or alert that sends no record never inherits the shell's "the record now": it is shown again."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        with self.assertRaises(Fail) as e:
            self.accept(self.view(a), card=True)
        self.assertIn("Look at its card again", str(e.exception))
        self.assertNotIn("landing_accepted", self.task)
        self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True))

    def test_the_card_is_checked_again_under_the_lock_its_accept_is_saved_under(self):
        """A newer hand-in saved between the Accept's check and its save: the Accept is refused, never saved for it."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        b = self.commit("more")
        opens = []

        def opened():
            opens.append(1)
            if len(opens) == 2:
                self.task["head"] = b   # another hand-in, saved by then
        with self.assertRaises(Fail) as e:
            self.accept(self.view(b), commit=a, into="main", card=True, opened=opened)
        self.assertIn(f"commit {b[:7]} into main now", str(e.exception))
        self.assertNotIn("landing_accepted", self.task)
        self.assertNotIn("accepted_at", self.task)

    def test_an_older_tasks_accept_never_merges_into_a_branch_it_wasnt_given_for(self):
        """A task started before the landing policy: its Accept's record is compared with GitHub's too."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.task.pop("landing_v", None)
        self.assertFalse(landing.new(self.task))
        self.assertFalse(self.accept(self.view(a, "release"), commit=a, into="main", card=True))
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now release).")
        self.assertEqual(landing.card(self.task), {"head": a, "into": "release"})

    def test_an_older_tasks_accept_never_merges_a_commit_pushed_outside_shepherdr(self):
        """A task started before the landing policy, its pull request pushed to b outside Shepherdr (Shepherdr still
        knows a): the card's Accept of a into main never merges b."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.task.pop("landing_v", None)
        b = "b" * 40   # GitHub's head now: pushed from elsewhere
        self.assertFalse(self.accept(self.view(b), commit=a, into="main", card=True), "no merge of b")
        self.assertEqual(self.task["state"], "ready")
        self.assertNotIn("landing_accepted", self.task, "a's Accept is not b's")
        self.assertTrue(self.task["waits_why"].startswith("Waits for your Accept"), self.task.get("waits_why"))

    def test_an_old_cards_accept_is_refused_when_accept_finds_its_pull_request(self):
        """No pull request on record (its agent opened it, ready never knew): Accept finds it (merge_gate.own_open_pr).
        An Accept from the app that names no record is checked against the record once it is found: nothing accepted,
        and the pull request is kept, so its card shows it."""
        from shepherdr_task import merge_gate
        self.settings({"merge": "ask"})
        self.round(NONE)
        b = self.handed_in("ask")
        pr = self.task.pop("pr")
        found = {"number": pr["number"], "url": pr["url"], "headRefOid": b}
        with mock.patch.object(merge_gate, "github", lambda s: pr["repo"]), \
                mock.patch.object(merge_gate, "pr_for_branch", lambda t, repo, strict=False, anywhere=False: found), \
                mock.patch.object(merge_gate, "branch_tip", lambda s, t: b), self.assertRaises(Fail) as e:
            self.accept(self.view(b), card=True)
        self.assertIn(f"it is commit {b[:7]} into main now: nothing accepted", str(e.exception))
        self.assertNotIn("landing_accepted", self.task)
        self.assertNotIn("merge_asked", self.task)
        self.assertEqual(self.task["pr"]["number"], pr["number"], "the pull request it found is kept")
        self.assertEqual(landing.card(self.task), {"head": b, "into": "main"}, "its card shows the record now")

    def test_an_accept_refused_at_the_merge_never_merges_the_next_commit_either(self):
        """The developer accepts a while GitHub already shows b (the merge holds it): their Accept and the merge it asked
        for end together, so b's hand-in under Ask me waits for b's own Accept and the scheduler never merges b. Older
        tasks too."""
        for older in (False, True):
            with self.subTest(older=older):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                b = "b" * 40
                self.assertFalse(self.accept(self.view(b), commit=a, into="main", card=True), "held, nothing merged")
                self.assertNotIn("merge_asked", self.task, "the Accept's ask ended with it")
                self.round(NONE, "one more fix")
                self.assertIsNone(self.ready())
                said = self.finalized()
                self.assertNotIn("already asked to merge it", said)
                self.assertNotIn("auto_merge", self.task)
                self.assertEqual(self.scheduler([{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}],
                                                auto=None), (False, []), "it waits for its own Accept")

    def test_an_accept_ends_with_its_destination_too(self):
        """Accept of a into main, its merge refused; the same commit handed in again while its card shows staging (a
        #730 hold since): the Accept and the merge it asked for end, it asks again under Ask me, nothing merges."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertTrue(self.refused_merge(a))
        self.task[landing.SHOWN] = "staging"
        self.assertIsNone(self.ready())
        said = self.finalized()
        self.assertNotIn("already asked to merge it", said)
        self.assertNotIn("auto_merge", self.task)
        self.assertNotIn("merge_asked", self.task)
        self.assertNotIn("landing_accepted", self.task)
        self.assertEqual(self.task["waits_why"], f"Waits for you to merge it: your Accept was for commit {a[:7]} into "
                                                 f"main, and it is commit {a[:7]} into staging now.")
        self.assertEqual(self.scheduler([{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}], auto=None),
                         (False, []))

    def test_an_old_cards_accept_never_merges_here_when_its_pull_request_goes_elsewhere(self):
        """No pull request on record, and the one GitHub lists for its branch merges into release, not its base: an
        Accept from the app that names no record merges nothing (here or on GitHub); the pull request is found and kept,
        and its card names release."""
        from shepherdr_task import github, merge_gate
        self.settings({"merge": "ask"})
        self.round(NONE)
        b = self.handed_in("ask")
        pr = self.task.pop("pr")
        listed = [{"number": pr["number"], "url": pr["url"], "isCrossRepository": False, "baseRefName": "release",
                   "headRefOid": b}]
        here = mock.Mock()
        with mock.patch.object(merge_gate, "github", lambda s: pr["repo"]), \
                mock.patch.object(github, "gh", lambda *a, **k: (True, json.dumps(listed), "")), \
                mock.patch.object(merge_gate, "branch_tip", lambda s, t: b), \
                mock.patch.object(merge_gate, "local_merge_msg", here), self.assertRaises(Fail) as e:
            self.accept(self.view(b, "release"), card=True)
        self.assertIn("nothing accepted", str(e.exception))
        here.assert_not_called()
        self.assertNotIn("landing_accepted", self.task)
        self.assertNotIn("accepted_at", self.task)
        self.assertEqual(self.task["pr"]["number"], pr["number"], "the pull request it found is kept")
        self.assertEqual(landing.card(self.task), {"head": b, "into": "release"}, "its card names where it would land")

    def test_the_merge_call_refuses_a_destination_github_changed_after_the_last_read(self):
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        v = self.view(a)
        # GitHub retargets the pull request after the merge read it, before the merge call: the call is never made
        self.assertFalse(self.accept(v, commit=a, into="main", now={**v, "baseRefName": "staging"}))
        self.assertEqual(self.task["state"], "ready", "a hold, never a failure sent to its worker")
        self.assertNotIn("merge_failed", self.task)
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now staging).")
        self.assertEqual(landing.card(self.task), {"head": a, "into": "staging"}, "its card shows where it would land")
        self.assertTrue(self.accept({**v, "baseRefName": "staging"}, commit=a, into="staging"))
        self.assertEqual(self.task["landings"][-1]["base"], "staging")

    def test_herdrs_own_merge_checks_the_destination_right_before_the_call_too(self):
        self.settings({"merge": "checks"})
        self.round(NONE)
        a = self.handed_in("checks")
        v = self.view(a)
        from shepherdr_task import issue_link, merge_guard, queue_owed, triage_fix
        calls = []
        gh = github_as(lambda: {**v, "baseRefName": "release"}, calls)
        with contextlib.ExitStack() as stack:
            for obj, name in ((issue_link, "merge_hold"), (queue_owed, "hold"), (triage_fix, "queue_hold"),
                              (vision_hold, "merge_hold"), (landing, "write")):
                stack.enter_context(mock.patch.object(obj, name, lambda *x, **k: None))
            stack.enter_context(mock.patch("shepherdr_task.main_breaks.hold", lambda *x, **k: None))
            ok, err, held = merge_guard.pr_merge(self.task, a, v=v, s=self.store, call=gh)
        self.assertEqual((ok, held), (False, True))
        self.assertEqual(err, landing.HELD)
        self.assertFalse([c for c in calls if c[:2] == ("pr", "merge")], "GitHub never asked to merge")
        self.assertEqual(landing.card(self.task)["into"], "release")


class AChatYesIsTheAccept(Base):
    """The developer's own message in their Assistant's chat that says yes to a Ready task is their Accept (#1063,
    chat_yes.py): its Assistant runs accept --chat-yes <its id>, and Shepherdr checks the message, never the caller's
    word. The messages are recorded as the service records them (page_send.record, an in-memory store);
    LandingDecisionStaysAnswerable's Accept reused as a class attribute, never subclassed."""
    _l = LandingDecisionStaysAnswerable
    accept = _l.accept
    del _l
    ASSISTANT = "assistant:sp1"

    def setUp(self):
        # this machine's own execution boundary policy (a root file where one is installed) never reaches the test
        from shepherdr_task import boundary
        p = mock.patch.object(boundary, "POLICY", os.path.join(os.path.dirname(os.path.abspath(__file__)), "no-such-policy"))
        p.start()
        self.addCleanup(p.stop)
        super().setUp()
        from shepherdr_task import agents, caller, outbox
        from memory_ports import MemoryConversations
        self.conv = MemoryConversations()
        self.who = self.ASSISTANT
        for p in (mock.patch.object(agents, "live_agents", lambda key: []),
                  mock.patch.object(outbox, "DbFile", lambda folder=None: self.conv),
                  mock.patch.object(caller, "caller", lambda *a, **k: self.who)):
            p.start()
            self.addCleanup(p.stop)
        self.task["space"] = "sp1"
        self.settings({"merge": "ask"})   # Merge: Ask me first: the developer's Accept lands it
        self.round(NONE)
        self.a = self.handed_in()

    def handed_in(self):
        self.assertIsNone(self.ready())
        self.policy("ask")
        self.task["state"], self.task["ready_at"] = "ready", landing_now()
        return self.task["head"]

    def wrote(self, cid, words, to=None, at=None):
        """The developer's message from the page, as the service records it -> its id."""
        from shepherdr_task import outbox, page_send
        with mock.patch.object(outbox, "now", lambda: at if at is not None else landing_now() + 1000):
            page_send.record(cid, to or self.ASSISTANT, words, storage=self.conv)
        return f"chat:{cid}"

    def view(self):
        return {"state": "OPEN", "headRefOid": self.a, "baseRefName": "main", "mergeable": "MERGEABLE",
                "mergeStateStatus": "CLEAN",
                "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}

    def refused(self, **k):
        with self.assertRaises(Fail) as e:
            self.accept(self.view(), by_agent=True, **k)
        self.assertNotIn("accepted_at", self.task, "nothing accepted")
        return str(e.exception)

    def test_its_assistants_accept_without_a_yes_still_waits_for_the_developer(self):
        self.assertIn(landing.MERGE_ASK, self.refused())

    def test_the_developers_chat_yes_lands_it_with_their_words(self):
        mid = self.wrote("c1", "Yes, merge the login fix")
        self.assertTrue(self.accept(self.view(), by_agent=True, chat_yes=mid), "merged on GitHub")
        self.assertEqual(self.task["merge_by"], "person", "the developer's Accept")
        self.assertEqual((self.task["accepted_chat"]["id"], self.task["accepted_chat"]["words"]),
                         ("chat:c1", "Yes, merge the login fix"))
        self.assertEqual(bound(self.task), {"head": self.a, "base": "main"}, "the commit Ready showed")

    def test_no_id_lists_the_developers_messages_since_the_ready(self):
        self.wrote("old", "an older yes", at=1)
        self.wrote("c1", "Yes, merge the login fix")
        why = self.refused(chat_yes="")
        self.assertIn("Pass --chat-yes <its id>", why)
        self.assertIn('chat:c1 "Yes, merge the login fix"', why)
        self.assertNotIn("an older yes", why, "only since it said Ready")

    def test_a_yes_from_before_the_ready_answers_an_earlier_hand_in(self):
        mid = self.wrote("old", "Yes", at=1)
        self.assertIn("came before it said Ready", self.refused(chat_yes=mid))

    def test_only_the_developers_own_message_in_that_assistants_chat(self):
        from shepherdr_task import outbox
        self.assertIn("isn't the developer's own message", self.refused(chat_yes="chat:none"))
        other = self.wrote("c2", "Yes", to="assistant:other")
        self.assertIn("isn't the developer's own message", self.refused(chat_yes=other))
        # an agent's chat to the Assistant is never recorded at all: the store's contract takes a chat from the
        # developer only, so no other sender's words can stand as one
        with self.assertRaises(outbox.Refused):
            outbox.deliver("chat:c3", "chat", [self.ASSISTANT], "Yes", sender="worker:SHEP-1", storage=self.conv)
        self.assertIn("isn't the developer's own message", self.refused(chat_yes="chat:c3"))

    def test_only_its_projects_assistant_names_one(self):
        mid = self.wrote("c1", "Yes")
        self.who = "worker:SHEP-1"
        self.assertIn("Only its project's Assistant", self.refused(chat_yes=mid))

    def test_a_chat_yes_never_lifts_its_assistants_own_on_hold(self):
        mid = self.wrote("c1", "Yes")
        self.task["on_hold"] = {"why": "x", "head": None}
        self.assertIn(landing.CHAT_HOLD, self.refused(chat_yes=mid))


def landing_now():
    from shepherdr_task.base import now
    return now()


class OneHeadOneDestination(Base):
    """An Accept binds one head and one destination on every merge path (dmalis/shepherdr#923, Codex's check of the
    approval record's last fix): GitHub's merge and its scheduled retry, Accept's merge here, `merge --rebased`. Each
    checks both right before it acts, and a change in either ends the Accept and any merge it asked for together:
    nothing merges, and the developer is asked again. OneApprovalRecord's helpers reused as class attributes, never
    subclassed. Each test is a must-keep for layer 8 (#832)."""
    _o = OneApprovalRecord
    view, handed_in, accept, scheduler = _o.view, _o.handed_in, _o.accept, _o.scheduler
    del _o
    DONE =[{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]

    def setUp(self):
        super().setUp()
        self.rounds = 2
        self.settings({"merge": "decides"})   # Merge: Your Assistant decides, set
        from shepherdr_task import agents
        live = mock.patch.object(agents, "live_agents", lambda key: [])
        live.start()
        self.addCleanup(live.stop)

    def pending(self, head, into="main"):
        """GitHub's view of its pull request at head into `into`, its check still running."""
        return {**self.view(head, into), "statusCheckRollup": [{"name": "Check", "status": "IN_PROGRESS", "conclusion": ""}]}

    def ended(self):
        """The Accept and every merge it asked for are over: nothing left to merge it on its own."""
        for k in ("landing_accepted", "merge_asked", "auto_merge", "dequeued", "merge_requested"):
            self.assertNotIn(k, self.task, k)
        self.assertEqual(self.task["state"], "ready", "Ready: the developer is asked again")

    def test_a_pending_retry_never_merges_a_commit_pushed_after_the_accept(self):
        """Case 1: the developer accepts a while its checks run; a restack pushes b (or, on an older task whose pull
        request was adopted, GitHub's head moves with nothing pushed by Herdr). The scheduler's retry never merges b."""
        for older, adopted in ((False, False), (True, False), (True, True)):
            with self.subTest(older=older, adopted=adopted):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                self.assertFalse(self.accept(self.pending(a), commit=a, into="main", card=True), "checks still run")
                self.assertEqual(self.task.get("auto_merge"), "checks", "accepted: it merges once its checks pass")
                b = self.commit("restacked onto a newer base")
                if not adopted:
                    self.task["head"], self.task["pushed"] = b, {"sha": b, "at": 1}   # stack.move's push
                self.assertEqual(self.scheduler(self.DONE, auto=None, at=b), (False, []), "b never merges on a's Accept")
                self.ended()
                self.assertTrue(self.task["waits_why"].startswith(landing.MOVED), self.task["waits_why"])
                self.assertEqual(self.scheduler(self.DONE, auto=None, at=b), (False, []), "nor on a later pass")

    def local(self, stack):
        """No pull request: GitHub has none for it (a folder with no GitHub remote); its agent told nothing for real."""
        from shepherdr_task import merge_gate
        self.task.pop("pr", None)
        for name, value in (("github", lambda s: None), ("github_unreachable", lambda s: None),
                            ("repo_archived", lambda s=None: None), ("tell", lambda s, t, msg, args=None: ("w1", False))):
            stack.enter_context(mock.patch.object(merge_gate, name, value))

    def test_a_local_accept_lands_only_the_commit_it_was_given_on(self):
        """Case 2: its branch moved after ready (its agent's later commit). Accept's merge here lands nothing, the
        person's own shell (no card) or the app's card, an older task too."""
        for older, card in ((False, False), (True, False), (True, True)):
            with self.subTest(older=older, card=card), contextlib.ExitStack() as stack:
                self.setUp()
                self.local(stack)
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                main = self.store.loc["folder"]
                was = self.git(main, "rev-parse", "main")
                b = self.commit("after ready")
                with self.assertRaises(Fail) as e:
                    self.accept(None, **({"commit": a, "into": "main", "card": True} if card else {}))
                self.assertIn(f"{b[:7]}", str(e.exception))
                self.assertEqual(self.git(main, "rev-parse", "main"), was, "nothing merged here")
                self.assertNotEqual(self.task["state"], "done")
                self.ended()

    def test_a_stale_nothing_to_merge_card_never_merges_a_commit_made_since(self):
        """Case 2: handed in with nothing to merge, then its agent commits; the old card's Mark as done (a bare --card:
        it showed no commit) never lands that commit."""
        for older in (False, True):
            with self.subTest(older=older), contextlib.ExitStack() as stack:
                self.setUp()
                self.local(stack)
                self.settings({"merge": "ask"})
                self.head()
                self.task.update(state="ready", ready_at=1, nothing_to_merge=True)
                self.task.pop("landing_v") if older else None
                landing.keep_cards(self.store.data["tasks"])
                self.assertNotIn(landing.CARD, self.task, "nothing to merge: its card shows no commit")
                main = self.store.loc["folder"]
                was = self.git(main, "rev-parse", "main")
                self.commit("after ready")
                with self.assertRaises(Fail):
                    self.accept(None, card=True)
                self.assertEqual(self.git(main, "rev-parse", "main"), was, "nothing merged here")
                self.assertNotEqual(self.task["state"], "done")

    def rebased_merge(self, extra, raced=False):
        """The developer's Accept of a here while main moved (no fast-forward: its agent is asked to rebase and merge),
        then its agent rebases (extra: a commit of its own first; "binary": one that only changes a binary file's
        bytes; "revert": an edit and its revert; "tag": rebased onto a tag named main) and runs `merge --rebased`; raced: a commit its agent adds after the
        command read its branch. -> (a, main before)."""
        from shepherdr_task import launch
        a = self.handed_in("ask")
        main = self.store.loc["folder"]
        with open(os.path.join(main, "other.txt"), "w") as f:
            f.write("another task's\n")
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "another task's")
        self.assertFalse(self.accept(None, commit=a, into="main", card=True))
        self.assertTrue(self.task.get("merge_requested"), "its agent was asked to merge it")
        self.assertEqual(bound(self.task), {"head": a, "base": "main"})
        if extra == "binary":
            self.binary(b"\x89PNG\x00\x02")
        elif extra == "tag":   # a tag named main: another's work (extra.txt) on top of the branch main
            self.git(main, "tag", "main", self.git(main, "commit-tree", "-p", "refs/heads/main", "-m", "extra",
                                                   self.extra_tree(main)))
        elif extra == "revert":
            self.commit("an edit")
            self.git(self.wt, "revert", "--no-edit", "HEAD")
        elif extra:
            self.commit("more work after the Accept")
        self.git(self.wt, "rebase", "-q", "refs/tags/main" if extra == "tag" else "main")
        was = self.git(main, "rev-parse", "refs/heads/main")
        labels = {"shepherdr.task": self.store.key(self.task)}
        from shepherdr_task import merge_gate
        read = merge_gate.branch_tip

        def tip(s, t):   # raced: its agent commits right after the command read the branch
            at = read(s, t)
            self.commit("raced in after the check") if raced else None
            return at
        with mock.patch.object(vision_hold, "by_person", lambda args=None: False), \
                mock.patch.object(launch, "caller_labels", lambda: labels), mock.patch.object(merge_gate, "branch_tip", tip):
            commands.cmd_merge(argparse.Namespace(id=1, by_agent=False, json=False, rebased=True))
        return a, was

    def binary(self, data):
        """A commit of logo.png's bytes in its worktree."""
        with open(os.path.join(self.wt, "logo.png"), "wb") as f:
            f.write(data)
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", "the logo")

    def test_merge_rebased_lands_only_the_accepted_change(self):
        """Case 2: `merge --rebased` fast-forwards only the accepted commit's own change, rebased; a commit its agent
        added after the Accept ends the Accept and its merge request: nothing lands. A binary file's new bytes too
        (review round 1: a diff's summary of a binary file reads the same whatever its bytes)."""
        for extra in (True, "binary", "revert"):
            with self.subTest(extra=extra), contextlib.ExitStack() as stack:
                self.setUp()
                self.local(stack)
                self.settings({"merge": "ask"})
                with open(os.path.join(self.wt, "logo.png"), "wb") as f:
                    f.write(b"\x89PNG\x00\x01")   # in the accepted commit
                self.round(NONE)
                with self.assertRaises(Fail) as e:
                    self.rebased_merge(extra=extra)
            self.assertIn("nothing merged", str(e.exception))
            main = self.store.loc["folder"]
            self.assertNotEqual(self.git(main, "rev-parse", "main"), self.git(self.wt, "rev-parse", "HEAD"))
            self.ended()

    def test_merge_rebased_lands_the_accepted_commit_rebased(self):
        with contextlib.ExitStack() as stack:
            self.local(stack)
            self.settings({"merge": "ask"})
            with open(os.path.join(self.wt, "logo.png"), "wb") as f:
                f.write(b"\x89PNG\x00\x01")   # a binary file in it lands as accepted
            self.round(NONE)
            self.rebased_merge(extra=False)
            main = self.store.loc["folder"]
            self.assertEqual(self.git(main, "rev-parse", "main"), self.git(self.wt, "rev-parse", "HEAD"), "landed")
            self.assertEqual(landing.merged_in(self.store, self.task), self.git(self.wt, "rev-parse", "HEAD"),
                             "the base's reflog names its branch, for done")

    def test_merge_rebased_lands_the_commit_it_checked_never_a_later_one(self):
        """Review round 2: a commit its agent adds after `merge --rebased` read its branch never lands: the base moves to
        the very commit it checked."""
        with contextlib.ExitStack() as stack:
            self.local(stack)
            self.settings({"merge": "ask"})
            self.round(NONE)
            self.rebased_merge(extra=False, raced=True)
            main = self.store.loc["folder"]
            self.assertEqual(self.git(main, "rev-parse", "main"), self.git(self.wt, "rev-parse", "HEAD~1"))
            self.assertEqual(landing.merged_in(self.store, self.task), self.git(self.wt, "rev-parse", "HEAD~1"))

    def test_an_accept_never_takes_a_retarget_known_while_checks_run(self):
        """Case 3: GitHub shows the pull request into staging while its card still says main and its checks run: the
        Accept saves no approval and schedules no retry; its card names staging."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertFalse(self.accept(self.pending(a, "staging"), commit=a, into="main", card=True))
        self.ended()
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now staging).")
        self.assertEqual(landing.card(self.task), {"head": a, "into": "staging"}, "its card asks again, for staging")

    def test_an_accept_never_takes_a_retarget_known_while_github_catches_up(self):
        """Review round 1: GitHub shows the pull request into staging and not yet the commit Herdr pushed: the branch is
        checked all the same, so the Accept saves no approval and schedules no retry."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.task["pushed"] = {"sha": a, "at": 10 ** 13}   # just pushed: GitHub still catching up
        self.assertFalse(self.accept(self.pending("f" * 40, "staging"), commit=a, into="main", card=True))
        self.ended()
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now staging).")
        self.assertEqual(landing.card(self.task), {"head": a, "into": "staging"})

    def test_a_retarget_the_scheduler_reads_ends_the_accept_for_the_old_branch(self):
        """Review round 1: accepted into staging (its card's #730 hold), then GitHub shows it into release: the tick's
        read (landing.checks_done) moves the card, and the Accept for staging ends with the merge it asked for."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.task.update({landing.SHOWN: "staging", "landing_accepted": {"head": a, "base": "staging"},
                          "merge_asked": 1, "auto_merge": "checks", "merge_by": "person"})
        landing.checks_done(self.store, self.task, self.view(a, "release"), "passed")
        self.ended()
        self.assertEqual(landing.card(self.task), {"head": a, "into": "release"})

    def test_the_scheduler_s_own_read_ends_an_accept_for_another_branch(self):
        """Review round 2, through the scheduler's own read of its pull request (tick.facts, not faked): accepted into
        staging while checks run, GitHub then shows it into main (its base) and later into staging again, checks
        passed: no merge without a fresh Accept. And a read into release while GitHub catches up with Herdr's push."""
        from shepherdr_task import ghbatch, tick
        for catching_up in (False, True):
            with self.subTest(catching_up=catching_up):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.assertFalse(self.accept(self.pending(a, "staging"), commit=a, into="main", card=True))
                self.task.pop("waits_why", None)
                self.assertTrue(self.accept(self.pending(a, "staging"), commit=a, into="staging", card=True) is False)
                self.assertEqual(bound(self.task), {"head": a, "base": "staging"})
                self.assertEqual(self.task.get("auto_merge"), "checks")
                if catching_up:
                    self.task["pushed"] = {"sha": a, "at": 10 ** 13}
                into = "release" if catching_up else "main"
                v = self.pending("f" * 40 if catching_up else a, into)
                self.task["pr"]["checked"] = 0
                with mock.patch.object(tick, "answer", lambda *x: v), mock.patch.object(ghbatch, "asked", lambda *x: True), \
                        mock.patch.object(tick, "pr_view", lambda t: v), mock.patch.object(tick, "live_agents", lambda k: []):
                    tick.facts(self.store, self.task, {"done": [], "attention": [], "started": []})
                self.ended()
                self.task.pop(landing.SHOWN, None)
                self.assertEqual(self.scheduler(self.DONE, auto=None), (False, []), "never on the Accept it read away")

    def test_a_head_change_after_github_showed_the_accepted_commit_is_no_stale_read(self):
        """Review round 3: GitHub showed a when the developer accepted it, checks running; within the minutes after
        Herdr's push the scheduler reads b: that is a change, not GitHub catching up, and ends the Accept, so GitHub
        showing a again later merges nothing. An Accept given before GitHub showed its commit keeps waiting through such
        a read (the commit before the push), and merges once GitHub shows it."""
        from shepherdr_task import ghbatch, tick
        for seen in (True, False):
            with self.subTest(seen=seen):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                if not seen:
                    self.task["pushed"] = {"sha": a, "at": 10 ** 13}
                self.assertFalse(self.accept(self.pending(a if seen else "e" * 40), commit=a, into="main", card=True))
                self.task["pushed"] = {"sha": a, "at": 10 ** 13}
                v = self.pending(("b" if seen else "e") * 40)
                self.task["pr"]["checked"] = 0
                with mock.patch.object(tick, "answer", lambda *x: v), mock.patch.object(ghbatch, "asked", lambda *x: True), \
                        mock.patch.object(tick, "pr_view", lambda t: v), mock.patch.object(tick, "live_agents", lambda k: []):
                    tick.facts(self.store, self.task, {"done": [], "attention": [], "started": []})
                if seen:
                    self.ended()
                    self.assertEqual(self.scheduler(self.DONE, auto=None), (False, []), "never on the Accept it read away")
                    self.ended()   # a new ask: Ready for the developer's Accept, nothing left to merge it on its own
                    self.assertEqual(landing.card(self.task)["head"], a, "its card shows a, to accept again")
                else:
                    self.assertEqual(bound(self.task), {"head": a, "base": "main"}, "a stale read keeps the Accept")
                    self.assertTrue(self.scheduler(self.DONE, auto=None)[0], "merged once GitHub shows a")

    def test_merge_rebased_never_compares_with_a_tag_named_as_its_base(self):
        """Review round 3: a tag named main on a commit of another's work, and its agent rebased onto that tag: the
        check reads the branch main, so that other work is a commit added on the way, and nothing lands."""
        with contextlib.ExitStack() as stack:
            self.local(stack)
            self.settings({"merge": "ask"})
            self.round(NONE)
            main = self.store.loc["folder"]
            with self.assertRaises(Fail) as e:
                self.rebased_merge(extra="tag")
            self.assertIn("nothing merged", str(e.exception))
            self.assertNotIn("extra.txt", self.git(main, "ls-tree", "--name-only", "refs/heads/main"))

    def extra_tree(self, main):
        """The tree of the branch main plus extra.txt."""
        blob = subprocess.run(["git", "-C", main, "hash-object", "-w", "--stdin"], input="another's\n", text=True,
                              capture_output=True, check=True).stdout.strip()
        listing = "".join(ln + "\n" for ln in [*self.git(main, "ls-tree", "refs/heads/main").splitlines(),
                                                f"100644 blob {blob}\textra.txt"])
        return subprocess.run(["git", "-C", main, "mktree"], input=listing, text=True, capture_output=True,
                              check=True).stdout.strip()

    def test_a_new_commit_and_a_new_branch_in_one_read_say_both(self):
        """Review round 2: an Accept of a into main, and GitHub at b into staging in the same read: its card names both."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        b = "b" * 40
        self.assertFalse(self.accept(self.pending(b, "staging"), commit=a, into="main", card=True))
        self.ended()
        self.assertEqual(self.task["waits_why"], f"{landing.BASE_MOVED} (main, now staging): your Accept was for "
                                                 f"{a[:7]}, and it is at bbbbbbb now. Its agent hands it in again at "
                                                 "that commit (ready) before it can merge.")

    def test_the_merge_call_reads_its_branch_exactly(self):
        """Review round 1: GitHub's answer right before the merge call names release followed by a non-breaking space,
        another branch than the accepted release: never merged (gh's output is stripped, so it is read as JSON)."""
        from shepherdr_task.github_port import GhCli, moved
        calls = []

        def gh(*args):
            calls.append(args)
            return (True, json.dumps({"baseRefName": "release\u00a0"}) + "\n", "") if args[:2] == ("pr", "view") else \
                (True, "", "")
        ok, err = GhCli(gh).merge("o/r", 7, "a" * 40, "x@users.noreply.github.com", base="release")
        self.assertFalse(ok)
        self.assertEqual(moved(err), "release\u00a0")
        self.assertNotIn(("pr", "merge"), [c[:2] for c in calls])
        self.assertEqual(GhCli(gh).merge("o/r", 7, "a" * 40, "x@users.noreply.github.com", base="release\u00a0"),
                         (True, ""), "the same branch, exactly: merged")

    def test_an_accept_binds_the_commit_its_card_showed_never_another_head(self):
        """Case 4: --commit a (the card) with --head b (a vision pair's head): nothing accepted."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        b = self.commit("later")
        with self.assertRaises(Fail) as e:
            self.accept(self.view(b), commit=a, into="main", card=True, head=b)
        self.assertIn("nothing accepted", str(e.exception))
        self.assertNotIn("landing_accepted", self.task)
        self.assertNotIn("accepted_at", self.task)
        self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True, head=a), "one head: accepted")
        self.assertEqual(self.task["landings"][-1]["head"], a)

    def test_an_archived_repo_finds_a_pull_request_into_another_branch(self):
        """Case 5: its GitHub repo archived, a pull request for its branch open into release (not its base): Accept
        merges nothing here, and says why."""
        from shepherdr_task import github, merge_gate
        self.settings({"merge": "ask"})
        self.round(NONE)
        b = self.handed_in("ask")
        pr = self.task.pop("pr")
        listed = [{"number": pr["number"], "url": pr["url"], "isCrossRepository": False, "baseRefName": "release",
                   "headRefOid": b}]
        main = self.store.loc["folder"]
        was = self.git(main, "rev-parse", "main")
        with mock.patch.object(merge_gate, "github", lambda s: None), \
                mock.patch.object(merge_gate, "github_unreachable", lambda s: None), \
                mock.patch.object(merge_gate, "repo_archived", lambda s=None: "o/r"), \
                mock.patch.object(github, "gh", lambda *a, **k: (True, json.dumps(listed), "")), \
                self.assertRaises(Fail) as e:
            self.accept(None)
        self.assertIn(f"pull request #{pr['number']} on o/r, which is archived", str(e.exception))
        self.assertEqual(self.git(main, "rev-parse", "main"), was, "nothing merged here")
        self.assertNotEqual(self.task["state"], "done")


class TheSwitches(unittest.TestCase):

    def test_merges_old_words_still_parse(self):
        """dmalis/shepherdr#882: Ask me first is now Ask the developer first; the new value is Your Assistant decides."""
        for words, want in (("ask me first", "ask"), ("Ask me", "ask"), ("ask the person first", "ask"),
                            ("Ask the developer first", "ask"), ("your assistant decides", "decides"),
                            ("Your Assistant decides at ready", "decides"), ("assistant decides", "decides"),
                            ("decides", "decides"), ("after checks", "checks"), ("on its own when checks pass", "checks"),
                            ("on its own", "auto")):
            with self.subTest(words):
                t = {}
                settings_mod.set_task(t, "merge", words)
                self.assertEqual(t["set"]["merge"], want)
        with self.assertRaises(Fail) as e:
            settings_mod.set_task({}, "merge", "maybe")
        self.assertIn("your assistant decides", str(e.exception))

    def test_values_and_items(self):
        self.assertEqual([landing.not_green_of(x) for x in ("decides", "ask", "merge", "Ask", "x", None)],
                         ["decides", "ask", "merge", "ask", None, None])
        self.assertEqual(landing.not_green_of("Merge anyway", loose=True), "merge")
        self.assertEqual(landing.items_of("billing, Billing\n public   API ,,"), ["billing", "public API"])
        self.assertEqual(len(landing.items_of([f"p{i}" for i in range(20)])), landing.ITEMS_MAX)
        self.assertEqual(landing.items_of(3), [])
        self.assertEqual(len(landing.items_of(["x" * 500])[0]), landing.ITEM_MAX)

    def test_the_apps_words_and_limits_are_the_same(self):
        with open(os.path.join(ROOT, "web", "shared", "landing.ts")) as f:
            ts = f.read()
        self.assertIn(f"ITEM_MAX = {landing.ITEM_MAX}", ts)
        self.assertIn(f"ITEMS_MAX = {landing.ITEMS_MAX}", ts)
        self.assertIn(f"NOT_GREEN_KEY = '{landing.NOT_GREEN_KEY}'", ts)
        self.assertIn(f"ASK_FIRST_KEY = '{landing.ASK_FIRST_KEY}'", ts)
        self.assertIn(f"NOT_GREEN_DEFAULT: NotGreen = '{landing.NOT_GREEN_DEFAULT}'", ts)

    def test_on_hold_line_is_the_apps(self):
        with open(os.path.join(ROOT, "core", "tasks.js")) as f:
            js = f.read()
        self.assertIn("return `On hold: ${String(h.why || \"\").split(/\\s+/).filter(Boolean).join(\" \") || \""
                      + landing.UNDECIDED + "\"}`;", js)
        self.assertEqual(landing.on_hold_line({"on_hold": {"why": "a\nb  c"}}), "On hold: a b c", "one line, as the app's")
        self.assertIsNone(landing.on_hold_line({"on_hold": {"why": "x", "head": "a"}, "head": "b"}), "another commit")
        self.assertEqual(landing.on_hold_line({"on_hold": {}}), "On hold: " + landing.UNDECIDED)


class ReviewRoundOne(Base):
    """The review's round 1 findings, each kept fixed."""

    def test_a_named_item_holds_for_the_run_though_a_later_round_says_none(self):
        self.use("decides", ["billing"])
        self.rounds = 2
        self.round(BILLING)
        self.round(NONE, "again")
        self.assertEqual(landing.named_this_run(self.task), ["billing"])
        self.assertEqual(self.policy("auto"), "ask")
        self.assertIn("billing", self.task["landing_held"]["why"])

    def test_the_persons_decision_wait_takes_only_their_answer(self):
        self.use("ask")
        self.round(MUST)
        self.ready()
        ask = self.task["ask"]
        with self.assertRaises(Fail):
            landing.answer(self.store, self.task, ask["id"], "merge", "", "assistant")
        self.assertNotIn("landing_decision", self.task)

    def test_the_persons_accept_holds_across_a_wait_for_checks_at_that_commit_only(self):
        self.use("decides", ["billing"])
        a = self.round(BILLING)
        self.assertEqual(self.policy("auto"), "ask")
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD, "the tick's merge: held")
        self.task["landing_accepted"] = {"head": a, "base": landing.base_of(self.task)}   # the person's Accept
        self.assertIsNone(landing.merge_hold(self.store, self.task, a), "the tick's retry merges what they accepted")
        self.task["landing_held"] = {"why": "x"}
        self.assertEqual(landing.merge_hold(self.store, self.task, "e" * 40), landing.HELD, "another commit: not theirs")

    def test_a_decision_that_no_longer_speaks_for_the_base_holds_the_merge(self):
        self.use("decides")
        a = self.round(MUST)
        self.ready()
        self.decide("merge")
        self.policy("auto")
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))
        self.task["pr"]["base"] = "release"   # its pull request moved to another base after the decision
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertIn(landing.UNBOUND, self.task["waits_why"])

    def test_merged_by_says_who(self):
        self.assertEqual(landing.merged_by({}), "shepherdr")
        self.assertEqual(landing.merged_by({}, accept=True), "person")
        self.assertEqual(landing.merged_by({"merge_by": "agent"}, accept=True), "agent")
        self.assertEqual(landing.merged_by({"merge_by": "person"}), "person")
        rec = {"review": "passed", "deferred": [], "by": "agent"}
        self.assertIn("- Merged by: an agent's Merge (nothing in it was the person's to decide)", landing.text(rec))

    def test_an_agents_merge_is_refused_on_a_hold_that_is_the_persons(self):
        self.use("decides", ["billing"])
        self.round(BILLING)
        self.policy("auto")
        with self.assertRaises(Fail) as e:
            commands.cmd_merge(argparse.Namespace(id=1, by_agent=True, json=False))
        self.assertIn(landing.AGENT, str(e.exception))
        self.assertNotIn("merge_by", self.task, "nothing changed")

    def test_no_merge_without_its_record_on_disk(self):
        from shepherdr_task import issue_link, merge_guard, queue_owed, triage_fix
        a = self.round(NONE)
        self.policy("auto")

        def boom():
            raise OSError("disk full")
        self.store.save = boom
        why = landing.saved_first(self.store, self.task)
        self.assertTrue(why.startswith(landing.RECORD_WAITS) and "disk full" in why, why)
        calls = []

        def gh(*args):
            calls.append(args)
            return True, "", ""
        quiet = [(merge_guard, "hold"), (issue_link, "merge_hold"), (queue_owed, "hold"), (triage_fix, "queue_hold"),
                 (vision_hold, "merge_hold"), (landing, "write")]
        with contextlib.ExitStack() as stack:
            for obj, name in quiet:
                stack.enter_context(mock.patch.object(obj, name, lambda *x, **k: None))
            ok, err, held = merge_guard.pr_merge(self.task, a, v={}, s=self.store, call=gh)
        self.assertEqual((ok, held), (False, True))
        self.assertTrue(err.startswith(landing.RECORD_WAITS))
        self.assertFalse([c for c in calls if c[:2] == ("pr", "merge")], "GitHub never asked to merge")
        del self.task["landing_v"]
        self.assertIsNone(landing.saved_first(self.store, self.task), "a task briefed before: as before")

    def test_the_request_says_the_diff_and_the_checks_as_read(self):
        a = self.round(MUST)
        words = landing.diff_words(self.store, self.task, a, a)
        self.assertTrue(words.startswith(f"The change: git diff main...{a[:12]}"), words)
        self.assertNotIn("since its last review", words)
        b = self.commit("after review")
        self.assertIn(f"since its last review: git diff {a[:12]}..{b[:12]}", landing.diff_words(self.store, self.task, b, a))
        self.assertIn("none read yet", landing.checks_words(self.task, b))
        self.task["pr"]["checks"] = "passing"
        self.task["pr"]["checks_at"] = {"head": a}
        self.assertEqual(landing.checks_words(self.task, b), f"passing on an earlier commit ({a[:7]}); none read yet for {b[:7]}")
        self.assertEqual(landing.checks_words(self.task, a), f"passing on {a[:7]}")

    def test_from_another_machine_an_agent_neither_lands_nor_changes_the_switch(self):
        from shepherdr_task import cli, feedback_page
        with mock.patch.object(feedback_page, "in_agent_terminal", lambda: True):
            for land in (["--land", "merge"], ["--land=merge"]):
                with self.subTest(land), mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "mini", "answer", "X-1",
                                                                         "--wait", "a"] + land):
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(cli.main(), 1)
            for pair in ("review_not_green=merge", "tasks.review_not_green=ask"):
                with self.subTest(pair):
                    self.assertTrue(overrides.refusal(["--on", "mini", "edit", "X-1", "--set", pair]))


class ReviewRoundTwo(Base):
    """The final check's findings: what lands stays bound to what was decided and checked."""
    must_fix_used = ShepherdrDecides.must_fix_used   # its tests run once, in ShepherdrDecides

    def test_any_slot_that_names_an_item_holds_it(self):
        self.task["reviews"] = [{"result": "pass", "at": 10 ** 10, "ask_first": None,
                                 "slots": [{"ask_first": None}, {"ask_first": ["billing"]}]}]
        self.assertEqual(landing.named_this_run(self.task), ["billing"])

    def test_an_agents_merge_before_ready_meets_the_same_holds(self):
        self.round(MUST)
        self.head()
        self.assertEqual(self.task["state"], "running")
        agent = argparse.Namespace(by_agent=True)
        with mock.patch.object(commands, "merge_policy", lambda s, t: "auto"):
            self.assertIn(landing.UNBOUND, landing.refused(self.store, self.task, agent))
        with mock.patch.object(commands, "merge_policy", lambda s, t: "ask"):
            self.assertIn(landing.MERGE_ASK, landing.refused(self.store, self.task, agent))

    def test_an_agents_merge_sent_to_another_machine_says_so(self):
        from shepherdr_task import cli, feedback_page
        sent = []
        with mock.patch.object(feedback_page, "in_agent_terminal", lambda: True), \
                mock.patch.object(cli, "remote", lambda machine, argv: sent.append(argv) or 0), \
                mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "mini", "merge", "X-1"]):
            cli.main()
        self.assertTrue(sent and "--by-agent" in sent[-1], sent)

    def test_a_persons_wait_and_a_landing_request_take_only_their_own_answer(self):
        self.must_fix_used()
        a = self.task["ask"]
        agent = argparse.Namespace(wait=a["id"], by_agent=True)
        self.assertIn("--land", landing.answer_refused(self.store, self.task, a, agent, True))
        self.assertIsNone(landing.answer_refused(self.store, self.task, a, agent, False))
        mine = {"id": "p1", "person": True}
        self.assertIn("the person's to decide",
                      landing.answer_refused(self.store, self.task, mine, argparse.Namespace(wait="p1", by_agent=True), True))

    def test_a_decision_is_bound_to_the_base_history_it_was_asked_on(self):
        a = self.must_fix_used()
        ask = self.task["ask"]
        self.assertEqual(ask["landing_base"], "main")
        self.assertTrue(ask["landing_point"])
        with mock.patch.object(landing, "point", lambda s, t, head: "d" * 40):
            with self.assertRaises(Fail) as e:
                self.decide("merge")
            self.assertIn("another base", str(e.exception))
            self.assertNotIn("landing_decision", self.task)
            self.assertIsNone(landing.open_request(self.task, a, "main", "d" * 40), "asked again on the new history")
        self.decide("merge")
        self.assertEqual(self.task["landing_decision"]["point"], ask["landing_point"])
        self.assertIsNotNone(landing.decision(self.store, self.task, a))
        with mock.patch.object(landing, "point", lambda s, t, head: "d" * 40):
            self.assertIsNone(landing.decision(self.store, self.task, a), "what was decided isn't what merges")

    def test_the_persons_accept_is_of_its_head_and_base(self):
        a = self.round(NONE)
        self.head()
        self.task["landing_accepted"] = {"head": a, "base": "main"}
        self.assertTrue(landing.accepted(self.task, a))
        self.assertFalse(landing.accepted(self.task, "e" * 40))
        self.task["pr"]["base"] = "release"
        self.assertFalse(landing.accepted(self.task, a), "another base than they accepted")
        self.task["landing_accepted"] = a
        self.assertFalse(landing.accepted(self.task, a), "an older bare head is no Accept of this base")

    def test_github_showing_another_base_holds_the_merge(self):
        self.task["landing_accepted"] = {"head": "a" * 40, "base": "main"}
        self.task["auto_merge"] = "auto"
        self.assertIsNone(landing.view_hold(self.task, {"baseRefName": "main"}))
        self.assertEqual(landing.view_hold(self.task, {"baseRefName": "release"}), landing.HELD)
        self.assertIn(landing.BASE_MOVED, self.task["waits_why"])
        self.assertNotIn("landing_accepted", self.task)
        self.assertNotIn("auto_merge", self.task)
        self.assertEqual(landing.view_hold(self.task, {"baseRefName": "release"}, accept=True), landing.HELD,
                         "their own Accept was given for the base their card showed")

    def test_a_decision_made_before_its_checks_waits_for_all_of_them(self):
        from shepherdr_task import merge_guard
        a = self.must_fix_used()
        self.assertFalse(self.task["ask"]["landing_checks"])
        self.assertIn("waits for all of them to finish", self.task["ask"]["q"])
        self.decide("merge")
        self.assertIs(self.task["landing_decision"]["checks_seen"], False)
        running = {"baseRefName": "main", "headRefOid": a,
                   "statusCheckRollup": [{"name": "lint", "status": "IN_PROGRESS", "conclusion": ""}]}
        self.assertEqual(landing.view_hold(self.task, running), merge_guard.RUNNING)
        self.assertIn(merge_guard.RUNNING, (commands.CHECKS_RUNNING,), "a wait, never a failure")
        done = {"baseRefName": "main", "headRefOid": a,
                "statusCheckRollup": [{"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        self.assertIsNone(landing.view_hold(self.task, done))
        self.task["landing_decision"]["checks_seen"] = True
        self.assertIsNone(landing.view_hold(self.task, running), "decided on its checks: as the merge settings say")
        self.task["pr"].update(checks="passed", checks_at={"head": a})
        self.assertTrue(landing.checks_read(self.task, a))
        self.assertFalse(landing.checks_read(self.task, "e" * 40))

    def test_a_follow_up_names_its_issue_never_a_comment(self):
        url = "https://github.com/o/r/issues/41"
        self.assertEqual(landing.issue_url({"state": "filed"}, {"state": "posted", "url": url + "#issuecomment-9"}), url)
        self.assertEqual(landing.issue_url({"state": "filed", "outcome": {"url": url}},
                                           {"state": "posted", "url": "https://github.com/o/r/issues/7#issuecomment-1"}), url)
        self.assertIsNone(landing.issue_url({}, {"state": "waiting"}))
        a = self.must_fix_used()
        self.decide("follow-up", "Say fixed on the error page too")
        [f] = self.task["follow_ups"]
        rows = {}

        @contextlib.contextmanager
        def problems():
            yield rows
        with mock.patch.object(feedback, "problems", problems), \
                mock.patch.object(feedback, "add_report", lambda ps, key, rep, fix=None, kind=None: ps.setdefault(key, {"line": rep["line"]})), \
                mock.patch.object(feedback, "problems_read", lambda: rows):
            landing.follow_ups_pass(self.store, self.task)
            rows[f["key"]].update(state="filed", outcome={"url": url},
                                  post={"state": "posted", "url": url + "#issuecomment-9"})
            landing.follow_ups_pass(self.store, self.task)
        self.assertEqual([f["state"], f["issue"], f["url"], f["repo"]], ["filed", 41, url, "o/r"])
        self.assertIn("(#41)", landing.text(landing.record(self.store, self.task, a)))


class LocalMergeIsTheCheckedTip(Base):
    """A merge here lands exactly the commit its record names."""

    def setUp(self):
        super().setUp()
        del self.task["pr"]
        self.main = self.store.loc["folder"]
        self.a = self.round(NONE)
        self.head()

    def test_accept_refuses_a_branch_moved_since_it_was_handed_in(self):
        b = self.commit("after ready")
        with self.assertRaises(Fail) as e:
            landing.local_record(self.store, self.task, accept=True, exact=True)
        self.assertIn(f"its branch is at {b[:7]}, not {self.a[:7]}", str(e.exception))
        self.assertNotIn("landing_local", self.task)
        self.assertFalse(self.task.get("landings"), "no record for a commit that doesn't merge")

    def test_the_fast_forward_lands_the_recorded_tip_only(self):
        landing.local_record(self.store, self.task, accept=True, exact=True)
        self.assertEqual(self.task["landing_local"], self.a)
        self.assertEqual(self.task["landings"][-1]["head"], self.a)
        self.commit("raced in after the record")
        self.assertFalse(commands.ff_merge(self.store, self.task), "moved since its record: never merged here")
        self.assertNotEqual(self.git(self.main, "rev-parse", "main"), self.a)
        self.git(self.wt, "reset", "-q", "--hard", self.a)
        self.assertTrue(commands.ff_merge(self.store, self.task))
        self.assertEqual(self.git(self.main, "rev-parse", "main"), self.a)

    def test_its_agents_fast_forward_checks_the_caller_and_the_holds_again(self):
        # SD-576, the Assistant's targeted fix: the merge message's step 3 was git by hand, which no hold could stop. It
        # is a command now: only a merge that was asked, only from the task's own agent (or the person), and only while
        # the holds read now allow it
        from shepherdr_task import launch
        msg = commands.local_merge_msg(self.store, self.task)
        self.assertIn(f"merge {self.store.ref(self.task)} --folder", msg)
        self.assertIn("--rebased", msg)
        self.assertNotIn("--ff-only", msg)
        self.assertNotIn("fetch .", msg)
        was, tip = self.git(self.main, "rev-parse", "main"), self.a
        self.assertNotEqual(was, tip)
        labels = {"shepherdr.task": self.store.key(self.task)}
        args = lambda: argparse.Namespace(id=1, by_agent=False, json=False, rebased=True)

        def refused(words):
            with self.assertRaises(Fail) as e:
                commands.cmd_merge(args())
            self.assertIn(words, str(e.exception))
            self.assertEqual(self.git(self.main, "rev-parse", "main"), was, "main never moved")
        with mock.patch.object(vision_hold, "by_person", lambda args=None: False), \
                mock.patch.object(launch, "caller_labels", lambda: labels):
            refused("no merge here was asked for it")
            self.task.update(merge_requested=1, merge_by="agent")
            labels = {"shepherdr.task": "someone-else#9"}
            refused("only its own agent")
            labels = {"shepherdr.task": self.store.key(self.task)}
            self.proof = True   # proof asked for and none yet: a hold that is the person's, read now
            refused("isn't merged here")
            self.task["merge_by"] = "person"   # the person's own Accept asked for this merge: their holds are passed
            commands.cmd_merge(args())
        self.assertEqual(self.git(self.main, "rev-parse", "main"), tip)
        self.assertEqual(landing.merged_in(self.store, self.task), tip, "the base's reflog names it, for done")

    def test_its_agents_merge_says_it_rebases_and_what_landed(self):
        landing.local_record(self.store, self.task)
        landing.rebasing(self.store, self.task)
        rec = self.task["landings"][-1]
        self.assertIn(f"- Commit: {self.a[:7]}, rebased onto main by its agent before it lands", landing.text(rec))
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        landing.landed(self.store, self.task)
        self.assertIn(f"; landed as {self.a[:7]}", landing.text(rec))

    def test_what_landed_is_its_own_commit_never_a_later_one_on_the_base(self):
        landing.local_record(self.store, self.task)
        landing.rebasing(self.store, self.task)
        rec = self.task["landings"][-1]
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "another task's")
        self.assertNotEqual(self.git(self.main, "rev-parse", "main"), self.a)
        landing.landed(self.store, self.task)
        self.assertEqual(rec["landed"], self.a)

    def test_a_merge_after_a_rebase_records_the_commit_that_landed(self):
        # SD-576 (dmalis/shepherdr#750): its agent rebases onto a newer main, merges, and deletes its branch before done
        landing.local_record(self.store, self.task)
        landing.rebasing(self.store, self.task)
        rec = self.task["landings"][-1]
        with open(os.path.join(self.main, "other.txt"), "w") as f:
            f.write("another task's\n")
        self.git(self.main, "add", "-A")
        self.git(self.main, "commit", "-q", "-m", "another task's")
        self.git(self.wt, "rebase", "-q", "main")
        rebased = self.git(self.wt, "rev-parse", "HEAD")
        self.assertNotEqual(rebased, self.a)
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.git(self.main, "worktree", "remove", "--force", self.wt)
        self.git(self.main, "branch", "-q", "-D", "task/1")
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "a later one on main")
        landing.landed(self.store, self.task)
        self.assertEqual(rec["landed"], rebased)
        self.assertIn(f"; landed as {rebased[:7]}", landing.text(rec))

    def test_the_commit_that_landed_after_a_fix_or_a_conflict_on_the_rebase(self):
        """Review round 1: its merge steps say to fix failing checks after the rebase, and a rebase can stop on a
        conflict it resolves: what landed is then neither the branch's rebased copy of its handed-in tip nor anything
        merged_here() finds once the branch is gone. The base's own reflog of that merge says it; done counts it."""
        landing.local_record(self.store, self.task)
        landing.rebasing(self.store, self.task)
        rec = self.task["landings"][-1]
        with open(os.path.join(self.main, "login.txt"), "w") as f:
            f.write("another task's words in the same file\n")
        self.git(self.main, "add", "-A")
        self.git(self.main, "commit", "-q", "-m", "another task's")
        stopped = subprocess.run(["git", "-C", self.wt, "rebase", "-q", "main"], capture_output=True, text=True)
        self.assertNotEqual(stopped.returncode, 0, "the rebase stops on the conflict")
        with open(os.path.join(self.wt, "login.txt"), "w") as f:
            f.write("resolved\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "-c", "core.editor=true", "rebase", "--continue")
        self.commit("the check it fixed after the rebase")
        tip = self.git(self.wt, "rev-parse", "HEAD")
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.git(self.main, "worktree", "remove", "--force", self.wt)
        self.git(self.main, "branch", "-q", "-D", "task/1")
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "a later one on main")
        self.assertTrue(landing.agent_merged(self.store, self.task))
        landing.landed(self.store, self.task)
        self.assertEqual(rec["landed"], tip)
        # only a merge its reflog names for this very branch
        self.assertEqual(landing.merged_in(self.store, dict(self.task, branch="task/none")), None)

    def test_a_base_not_checked_out_moved_by_fetch_says_what_landed_too(self):
        landing.local_record(self.store, self.task)
        landing.rebasing(self.store, self.task)
        rec = self.task["landings"][-1]
        self.git(self.main, "checkout", "-q", "--detach")
        self.git(self.main, "fetch", "-q", ".", "task/1:main")
        self.git(self.main, "worktree", "remove", "--force", self.wt)
        self.git(self.main, "branch", "-q", "-D", "task/1")
        self.assertTrue(landing.agent_merged(self.store, self.task))
        landing.landed(self.store, self.task)
        self.assertEqual(rec["landed"], self.a)


class FinalCheckTwo(Base):
    """The last final check's findings: the person's holds are read live wherever a merge can start."""
    must_fix_used = ShepherdrDecides.must_fix_used   # its tests run once, in ShepherdrDecides

    def test_an_agents_merge_before_ready_meets_the_proof_hold(self):
        a = self.round(NONE)
        self.head()
        agent = argparse.Namespace(by_agent=True)
        with mock.patch.object(commands, "merge_policy", lambda s, t: "auto"):
            with mock.patch.object(proof_hold, "asked", lambda s, t: False):
                self.assertIsNone(landing.refused(self.store, self.task, agent))
            with mock.patch.object(proof_hold, "asked", lambda s, t: True):
                self.assertIn(proof_hold.WHY.rstrip("."), landing.refused(self.store, self.task, agent))
                self.task["proof"] = "a-proof-1"
                self.assertIsNone(landing.refused(self.store, self.task, agent))
        self.assertTrue(a)

    def test_a_queue_entry_from_outside_meets_the_holds_read_now(self):
        self.use("decides", ["billing"])
        a = self.round(BILLING)
        self.head()
        self.task["state"] = "ready"
        self.assertNotIn("landing_held", self.task)
        self.assertIn("billing", landing.queued_out(self.store, self.task, {"headRefOid": a}))
        self.task["landing_accepted"] = {"head": a, "base": "main"}
        self.assertIsNone(landing.queued_out(self.store, self.task, {"headRefOid": a}), "the person's own Accept")

    def test_a_blind_decision_waits_for_the_optional_checks_merge_checks_leaves_out(self):
        from shepherdr_task import github, merge_guard
        a = self.must_fix_used()
        self.decide("merge")
        lint = {"name": "lint", "status": "IN_PROGRESS", "conclusion": ""}
        test = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        v = {"baseRefName": "main", "headRefOid": a, "mergeStateStatus": "CLEAN", "statusCheckRollup": [lint, test]}
        with mock.patch.object(github, "required_checks", lambda t: ["test"]), \
                mock.patch.object(merge_guard, "known_red", lambda t, v: []):
            seen = github.merge_checks(self.task, v, now_=True)
        self.assertEqual(seen["statusCheckRollup"], [test], "the merge settings leave the optional one out")
        self.assertEqual(landing.view_hold(self.task, seen), merge_guard.RUNNING)

    def test_the_schedulers_batched_view_says_the_base(self):
        from shepherdr_task import ghbatch
        self.assertIn("baseRefName", ghbatch.PR)


class AskedOnce(Base):
    """dmalis/shepherdr#730, asked once (docs/specs/last-mile.md "Asked once"): a landing answer binds to the findings it
    answered (its product files' exact blob hashes), an ordered commit gets its decision once, only an explicit --land
    answer decides, and the next step and the review left are said up front."""
    must_fix_used = ShepherdrDecides.must_fix_used

    def side(self, path, words):
        """Commit a tests-or-docs file: the commit."""
        full = os.path.join(self.wt, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a") as f:
            f.write(words + "\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", words)
        return self.git(self.wt, "rev-parse", "HEAD")

    def worker_asks(self, q="Hand in?"):
        self.task["ask"] = {"id": "w" * 16, "q": q, "choices": [], "at": 1}
        return self.task["ask"]

    # 1: an answer binds to the findings it answered
    def test_a_tests_or_docs_commit_keeps_the_answer_and_a_product_commit_asks_only_what_it_changed(self):
        a = self.must_fix_used()
        self.decide("follow-up", "Say fixed on the error page too")
        b = self.side("test/test_login.py", "a test for the error page")
        self.assertIsNone(self.ready(), "a tests-only commit: the answer holds, no second request")
        self.side("docs/login.md", "how the login says fixed")
        self.assertIsNone(self.ready(), "docs only: the same")
        self.assertIsNone(landing.current(self.store, self.task, self.head()), "nor does the merge guard wait")
        c = self.commit("a product change after the answer")
        why = self.ready()
        self.assertIn("so Shepherdr decides", why, "product code changed: asked again")
        q = self.task["ask"]["q"]
        self.assertIn(f"git diff {a[:12]}..{c[:12]}", q)
        self.assertIn("its product files: login.txt", q)
        self.assertIn("changes product code", q)
        self.assertNotIn("the login still says broken", q, "never the old findings, answered already")
        self.assertNotIn("test_login.py", q.split("its product files:")[1])
        self.assertNotEqual(self.task["ask"]["landing"], b)

    def test_the_same_edit_moved_to_other_product_code_asks_again(self):
        # review: own changes compared without their places, so the same False -> True moved from the owner's check to the
        # guest's (a test beside it) kept the merge decided for the owner's
        main = self.store.loc["folder"]
        perm = "def owner():\n    return False\n\n\ndef guest():\n    return False\n"
        with open(os.path.join(main, "perm.py"), "w") as f:
            f.write(perm)
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "perm")
        self.git(self.wt, "merge", "-q", "--ff-only", "main")
        with open(os.path.join(self.wt, "perm.py"), "w") as f:
            f.write(perm.replace("False", "True", 1))
        self.git(self.wt, "commit", "-qam", "owners may delete")
        a = self.must_fix_used()
        self.decide("merge")
        with open(os.path.join(self.wt, "perm.py"), "w") as f:
            f.write(perm[::-1].replace("eslaF", "eurT", 1)[::-1])   # owner False again, guest True
        os.makedirs(os.path.join(self.wt, "test"), exist_ok=True)
        with open(os.path.join(self.wt, "test", "test_perm.py"), "w") as f:
            f.write("assert True\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", "guests may delete")
        def perm_lines(commit):
            d = commands.own_diff(self.wt, "main", commit)
            return re.search(r"diff --git a/perm\.py b/perm\.py\n(.*?)(?=\ndiff --git|\Z)", d, re.S).group(1)
        self.assertEqual(perm_lines(a), perm_lines(self.head()),
                         "the very case: the same lines added and taken away, in another place")
        self.assertFalse(landing.same_product(self.store, self.task, a, self.head()))
        self.assertEqual(self.task["landing_decision"]["product"], landing.product_blobs(self.task, a))
        self.assertNotEqual(self.task["landing_decision"]["product"], landing.product_blobs(self.task, self.head()),
                            "perm.py's blob changed")
        self.assertIn("so Shepherdr decides", self.ready(), "product code changed: asked again")
        self.assertIsNotNone(landing.current(self.store, self.task, self.head()), "and the merge guard waits")

    def test_a_decision_about_commit_a_never_authorizes_commit_b(self):
        a = self.must_fix_used()
        self.decide("merge")
        self.assertIsNotNone(landing.decision(self.store, self.task, a))
        b = self.commit("another product change")
        self.assertIsNone(landing.decision(self.store, self.task, b), "a merge said for a is not one for b")
        self.assertIsNotNone(landing.current(self.store, self.task, b), "the merge guard waits for b's own")
        self.assertIn("so Shepherdr decides", self.ready())
        self.assertEqual(self.task["ask"]["landing"], b)

    def test_a_decision_is_bound_to_the_blob_hashes_kept_with_it(self):
        a = self.must_fix_used()
        self.decide("merge")
        self.assertEqual(self.task["landing_decision"]["product"], landing.product_blobs(self.task, a))
        self.task["landing_decision"]["product"] = "0" * 64   # kept for other product files than a's
        self.task["ask"]["outcome"] = {"how": "answered", "at": 1}   # as answer closes it
        b = self.side("test/test_login.py", "a test")
        self.assertIsNone(landing.decision(self.store, self.task, b), "the kept hashes bind it, not a re-read of a")
        self.assertIn("so Shepherdr decides", self.ready())
        self.assertEqual(self.task["ask"]["landing"], b)

    def test_a_typed_reply_never_authorizes_a_merge(self):
        # the Assistant's order: only an explicit --land answer authorizes a merge, never a typed reply
        a = self.round(MUST)
        for words in ("Hand it in as is.", "Fix X, then hand it in as is."):
            ask = self.worker_asks()
            ask["outcome"] = {"how": "answered", "at": 1, "text": words}
            self.assertNotIn("landing_decision", self.task)
            self.assertIsNone(landing.decision(self.store, self.task, a))
        self.assertIn("so Shepherdr decides", self.ready(), "ready still asks for the landing decision")
        self.assertEqual(self.task["ask"]["landing"], a)

    def test_a_specs_document_is_docs_and_keeps_the_answer(self):
        # review: docs/specs/last-mile.md alone reopened the decision
        self.must_fix_used()
        self.decide("merge")
        self.side("docs/specs/last-mile.md", "the spec says it")
        self.assertIsNone(self.ready(), "a specs document: the answer holds")
        self.assertTrue(landing.side_file("docs/specs/last-mile.md"))
        self.assertFalse(landing.side_file("docs/specs/build.py"), "code in docs/specs is product code, asked again")
        self.assertFalse(landing.side_file("service/specs/build.py"), "a specs folder's code is product code")
        self.assertTrue(landing.side_file("docs/develop.md"), "the other documents under docs stay docs")
        self.assertFalse(landing.side_file("templates/worker.md"), "a document in another folder can be product (a prompt)")

    def test_code_in_the_specs_folder_asks_again(self):
        # the layout move's last fix hid it: before, fork/specs/build.py was product code, and docs/specs/build.py is too
        self.must_fix_used()
        self.decide("merge")
        self.side("docs/specs/build.py", "the build script")
        self.assertIn("so Shepherdr decides", self.ready(), "code in docs/specs: product code changed, asked again")

    def test_an_open_request_carries_over_a_tests_only_commit(self):
        a = self.must_fix_used()
        wid = self.task["ask"]["id"]
        self.side("tests/login.test.js", "the test")
        self.assertIn(f"wait {wid}", self.ready(), "the same request, never a second")
        self.assertEqual(self.task["ask"]["landing"], a)
        self.decide("merge")
        self.assertIsNone(self.ready(), "its answer speaks for the tests-only commit after it")

    def test_a_kept_decision_waits_for_the_new_commits_checks(self):
        from shepherdr_task import merge_guard
        self.must_fix_used()
        self.task["ask"]["landing_checks"] = True
        self.decide("merge")
        b = self.side("test/test_login.py", "a test")
        v = {"baseRefName": "main", "headRefOid": b, "statusCheckRollup": [{"name": "t", "status": "IN_PROGRESS"}]}
        self.assertEqual(landing.view_hold(self.task, v), merge_guard.RUNNING, "its checks were never seen")

    # 2: a commit ordered comes back once, after it
    def test_a_fix_asked_for_comes_back_once_after_it(self):
        self.must_fix_used()
        self.decide("fix", "Say fixed on the error page")
        self.assertIn("asked for one targeted fix", self.ready(), "no commit yet: its fix isn't made, no request")
        c = self.commit("the one fix")
        self.assertIn("so Shepherdr decides", self.ready())
        ask = self.task["ask"]
        self.assertIn("the one targeted fix asked for on", ask["q"])
        self.assertNotIn("Findings:", ask["q"])
        self.assertEqual(ask["choices"], ["Merge", "Merge and file a follow-up", "Put it on hold"])
        self.side("test/test_login.py", "its test")
        self.ready()
        self.assertEqual(self.task["ask"]["id"], ask["id"], "once: a test after the fix asks nothing more")
        self.assertEqual(self.task["ask"]["landing"], c)

    def test_a_fix_that_is_a_test_reaches_its_decision(self):
        # review: "Add a test for the error page", then that test committed, still told the worker to make the fix
        self.must_fix_used()
        self.decide("fix", "Add a test for the error page")
        self.task["ask"]["outcome"] = {"how": "answered", "at": 1}   # as answer closes it
        c = self.side("test/test_login.py", "the error page's test")
        self.assertIn("so Shepherdr decides", self.ready(), "the commit after the order is its fix: its decision, once")
        self.assertIn("the one targeted fix asked for on", self.task["ask"]["q"])
        self.assertEqual(self.task["ask"]["landing"], c)
        self.assertIsNone(landing.pending_fix(self.store, self.task, c), "no fix still owed")
        self.assertIn("your Assistant's landing decision (wait", landing.next_words(self.store, self.task))

    # 4: the next step up front
    def test_the_next_step_is_said_before_readys_checks(self):
        self.rounds = 2
        self.commit("work")
        self.assertIn("Next: a review round", landing.next_words(self.store, self.task))
        self.assertIn("isn't reviewed", landing.ready_first(self.store, self.task, self.wt, self.head()))
        self.reviewed()
        self.answer(self.task["review_launches"][-1], MUST)
        self.reviewed()
        self.assertIsNone(landing.ready_first(self.store, self.task, self.wt, self.head()), "ready's own words for a must-fix")
        self.commit("the fix")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], MUST)
        self.reviewed()
        self.assertIn("your Assistant decides its landing first", landing.next_words(self.store, self.task))
        self.assertIsNone(landing.ready_first(self.store, self.task, self.wt, self.head()), "rounds used: ready opens it")
        self.ready()
        self.assertIn("your Assistant's landing decision (wait", landing.next_words(self.store, self.task))

    def test_ready_says_a_round_is_due_before_it_fetches_or_asks_github(self):
        self.rounds = 2
        self.commit("work")

        def fetched(*a, **k):
            raise AssertionError("ready fetched or asked GitHub before saying a round is due")
        args = argparse.Namespace(id="SHEP-1", json=False, folder=None, summary="Done", details=None, pr=None,
                                  issue=None, vision=None, proof=None, agents_md=None, nothing=False, told=None)
        with mock.patch.object(commands, "own_core_check", lambda: None), \
                mock.patch.object(commands, "collision", fetched), \
                mock.patch.object(commands, "ready_words", lambda a: ("Done", None)), \
                mock.patch.object(commands.pr_body_file, "take", lambda a: None), \
                mock.patch.object(commands.issue_link, "refusal", fetched):
            with self.assertRaises(Fail) as e:
                commands.cmd_ready(args)
        self.assertIn("isn't reviewed", str(e.exception))
        # and a status line says it too
        with mock.patch.object(commands, "own_core_check", lambda: None), \
                mock.patch.object(commands, "live_agents", lambda key: []):
            commands.cmd_status(argparse.Namespace(id="SHEP-1", json=False, folder=None, text="Handing in", done=90,
                                                   left="5m"))
        v, text = self.said[-1]
        self.assertIn("Next: a review round", text)
        self.assertIn("Next: a review round", v["next"])

    def test_reviewed_says_what_follows_a_must_fix_in_the_last_round(self):
        # Feedback e5066f7a42: reviewed's must-fix with no rounds left names the step, and what When review isn't
        # fully green does then
        a = self.round(MUST)
        text = self.said[-1][1]
        self.assertIn(f"No review rounds are left (1 of 1 used): fix what must be fixed on {a[:7]}, commit, and say "
                      "ready", text)
        self.assertIn("When review isn't fully green: your Assistant decides its landing at ready.", text)

    def test_status_says_the_only_round_once_the_work_is_done(self):
        # Feedback a73edcb2bc: after the first of three commits each status ended "Next: a review round … (1 of 1
        # left)", and following it would have spent the task's one round on a third of the work
        self.rounds = 1
        self.commit("a third of the work")

        def status(done):
            with mock.patch.object(commands, "own_core_check", lambda: None), \
                    mock.patch.object(commands, "live_agents", lambda key: []):
                commands.cmd_status(argparse.Namespace(id="SHEP-1", json=False, folder=None, text="Working",
                                                       done=done, left="20m"))
            return self.said[-1]
        v, text = status(30)
        self.assertNotIn("review round", text)
        self.assertNotIn("next", v)
        v, text = status(90)
        self.assertIn("Next: a review round for", text)
        self.assertIn("run reviewed, not ready", v["next"])
        # a status with no percent, and ready itself, still say it as before
        self.assertIn("Next: a review round", landing.next_words(self.store, self.task))
        self.assertIn("Next: a review round", status(None)[1])

    def test_ready_says_a_landing_decision_is_next_before_it_fetches(self):
        # review: with the rounds used, ready reached its fetch before saying a decision comes next
        self.round(MUST)
        err = io.StringIO()
        seen = []

        def fetched(*a, **k):
            seen.append(err.getvalue())
            raise RuntimeError("stopped at the first slow check")
        args = argparse.Namespace(id="SHEP-1", json=False, folder=None, summary="Done", details=None, pr=None,
                                  issue=None, vision=None, proof=None, agents_md=None, nothing=False, told=None)
        with mock.patch.object(commands, "own_core_check", lambda: None), \
                mock.patch.object(commands, "collision", fetched), \
                mock.patch.object(commands, "ready_words", lambda a: ("Done", None)), \
                mock.patch.object(commands.pr_body_file, "take", lambda a: None), \
                mock.patch.object(commands.issue_link, "refusal", fetched), \
                contextlib.redirect_stderr(err):
            with self.assertRaises(RuntimeError):
                commands.cmd_ready(args)
        self.assertTrue(seen, "ready reached a slow check")
        self.assertIn("Next: your Assistant decides its landing", seen[0])
        self.assertIn("ready runs its checks first, then asks", seen[0])
        self.assertNotIn("landing", self.task.get("ask") or {}, "said only: the checks still come first")

    # 5: what review the task has left, in its question to the Assistant
    def test_a_question_says_what_review_is_left(self):
        from shepherdr_task import news
        self.round(MUST)
        self.worker_asks("Hand in or fix the copy?")
        words = news.typed_words(self.store, self.task, "")
        self.assertIn("Review: all 1 round used; no final check; if it isn't fully green then, its landing is yours", words)
        self.rounds = 3
        self.assertIn("Review: 2 of 3 rounds left; no final check", news.typed_words(self.store, self.task, ""))
class AtEveryMergePoint(Base):
    """SD-576 (dmalis/shepherdr#750): what lands is what the person's switches and holds allow, at every merge point."""
    must_fix_used = ShepherdrDecides.must_fix_used   # its tests run once, in ShepherdrDecides

    # 1. required proof, the local merge guard and the queue check read the holds now

    def test_proof_asked_and_missing_holds_before_ready_too(self):
        a = self.round(NONE)
        self.head()
        self.assertEqual(self.task["state"], "running")
        p = mock.patch.object(commands, "merge_policy", lambda s, t: "auto")   # Merge on its own
        p.start()
        self.addCleanup(p.stop)
        self.proof = True
        self.assertEqual(landing.queued_out(self.store, self.task, {"headRefOid": a}), proof_hold.WHY,
                         "an outside queue entry before ready comes out")
        self.task["auto_merge"] = "auto"
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD, "GitHub's merge call: held")
        self.assertEqual(self.task["waits_why"], proof_hold.WHY)
        self.assertNotIn("auto_merge", self.task)
        self.assertIsNone(landing.merge_hold(self.store, self.task, a, accept=True), "the person's own Accept merges")
        self.task["proof"] = "a-proof-1"
        self.assertIsNone(landing.queued_out(self.store, self.task, {"headRefOid": a}))
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))

    def test_the_queue_check_reads_the_holds_now_never_an_old_flag(self):
        self.rounds = 2
        a = self.round(NONE)
        self.head()
        self.task["state"] = "ready"
        self.task["landing_held"] = {"head": "e" * 40, "why": "Waits for your Accept: an older commit's hold."}
        merge = ["auto"]
        p = mock.patch.object(commands, "merge_policy", lambda s, t: merge[0])
        p.start()
        self.addCleanup(p.stop)
        self.assertIsNone(landing.queued_out(self.store, self.task, {"headRefOid": a}), "nothing holds this commit now")
        # review round 1: the Merge switch is read now too, as at every other merge point
        merge[0] = "ask"
        self.assertEqual(landing.queued_out(self.store, self.task, {"headRefOid": a}), landing.MERGE_ASK)
        self.task["landing_accepted"] = {"head": a, "base": landing.base_of(self.task)}
        self.assertIsNone(landing.queued_out(self.store, self.task, {"headRefOid": a}), "the person's own Accept of it")
        del self.task["landing_accepted"]
        merge[0] = "auto"
        self.use("decides", ["billing"])
        b = self.round(BILLING, "billing")
        self.head()
        self.assertIn("billing", landing.queued_out(self.store, self.task, {"headRefOid": b}))

    def test_a_task_started_before_this_policy_meets_proof_at_every_merge_point(self):
        """Review round 1: a task still on its old review rules (no landing_v) is held by Proof asked for and none yet
        at GitHub's merge call, the queue check and the folder merge guard, as one on this policy is."""
        from shepherdr_task import merge_guard
        a = self.round(NONE)
        self.head()
        del self.task["landing_v"]
        self.task.update(state="ready", auto_merge="auto")
        p = mock.patch.object(commands, "merge_policy", lambda s, t: "auto")
        p.start()
        self.addCleanup(p.stop)
        self.assertIsNone(landing.queued_out(self.store, self.task, {"headRefOid": a}))
        self.assertIsNone(landing.merge_hold(self.store, self.task, a))
        self.proof = True
        self.assertEqual(landing.queued_out(self.store, self.task, {"headRefOid": a}), proof_hold.WHY)
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertEqual(self.task["waits_why"], proof_hold.WHY)
        self.assertIn(proof_hold.WHY.rstrip("."), merge_guard.local(dict(self.task, pr=None), self.store))
        self.assertIsNone(landing.merge_hold(self.store, self.task, a, accept=True), "the person's own Accept merges")

    def test_the_local_merge_guard_checks_every_hold_that_is_the_persons(self):
        from shepherdr_task import merge_guard
        del self.task["pr"]
        self.rounds = 2
        a = self.round(NONE)
        self.head()
        self.task["state"] = "ready"
        p = mock.patch.object(commands, "merge_policy", lambda s, t: "auto")   # Merge on its own
        p.start()
        self.addCleanup(p.stop)
        self.assertIsNone(merge_guard.local(self.task, self.store))
        self.proof = True
        held = merge_guard.local(self.task, self.store)
        self.assertIn(proof_hold.WHY.rstrip("."), held)
        self.assertIn("won't merge on its own", held)
        self.assertIsNone(merge_guard.local(self.task, self.store, accept=True), "the person's own Accept")
        self.proof = None
        self.round(MUST, "after")
        self.head()
        self.assertIn(landing.UNBOUND, merge_guard.local(self.task, self.store), "no decision speaks for this commit")
        self.assertTrue(a)

    # 2. a refused reviewer starts again only on the person's own command

    def test_an_agents_go_ahead_starts_nothing(self):
        self.commit("fixed")
        self.reviewed()
        self.answer(self.task["review_launches"][-1], None, end="error")
        v, text = self.reviewed()
        self.assertIn("themselves, in their own terminal", text)
        runs = lambda: len([c for c in self.hc.calls if c[:2] == ["hc", "run"]])   # noqa: E731
        starts, launches = runs(), len(self.task["review_launches"])
        args = argparse.Namespace(id="SHEP-1", json=False, folder=None, report=None, commit=None, proof=None,
                                  go_ahead="The person said try again")
        with mock.patch.object(vision_hold, "by_person", lambda args=None: False):
            with self.assertRaises(Fail) as e:
                review_records.cmd_reviewed(args)
        self.assertIn("--go-ahead is the person's own", str(e.exception))
        self.assertIn('shepherdr-task reviewed SHEP-1 --go-ahead "<their own words>"', str(e.exception))
        self.assertEqual((runs(), len(self.task["review_launches"])), (starts, launches), "nothing started")
        v, text = self.reviewed(go_ahead="Try it again")   # the person's own command: started once
        self.assertIn("started your reviewer", text)
        self.assertEqual(runs(), starts + 1)

    # 3. a decision binds to the base commit too

    def main_commit(self, name, words):
        main = self.store.loc["folder"]
        with open(os.path.join(main, name), "a") as f:
            f.write(words + "\n")
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", words)

    def test_a_decision_taken_before_main_moved_is_asked_again_when_what_lands_changes(self):
        a = self.must_fix_used()
        self.assertTrue(self.task["ask"]["landing_base_at"])
        self.decide("merge")
        self.assertEqual(self.task["landing_decision"]["base_at"], self.task["ask"]["landing_base_at"])
        self.main_commit("other.txt", "another task's change elsewhere")
        self.assertIsNotNone(landing.decision(self.store, self.task, a), "main moved elsewhere: the same change lands")
        self.main_commit("login.txt", "another task's change to the same file")
        self.assertIsNone(landing.decision(self.store, self.task, a), "what lands changed: not decided for")
        self.policy("auto")
        self.assertEqual(landing.merge_hold(self.store, self.task, a), landing.HELD)
        self.assertIn("so Shepherdr decides", self.ready(), "asked again")
        self.assertNotEqual(self.task["ask"]["landing_base_at"], self.task["landing_decision"]["base_at"])

    def test_the_merge_reads_the_base_github_lands_it_on_not_a_stale_ref_here(self):
        """Review round 1: this clone's base ref is behind GitHub's (nothing fetched since): the merge itself compares
        the decision's base commit with the one GitHub reports (baseRefOid), and holds when that moved in what it
        touches."""
        from shepherdr_task import merge_guard
        a = self.must_fix_used()
        self.decide("merge")
        was = self.task["landing_decision"]["base_at"]
        self.main_commit("login.txt", "another task's change to the same file")
        moved = self.git(self.store.loc["folder"], "rev-parse", "main")
        p = mock.patch.object(landing, "base_at", lambda s, t: was)   # the ref here: not fetched since
        p.start()
        self.addCleanup(p.stop)
        self.assertIsNotNone(landing.decision(self.store, self.task, a), "here it still looks decided")
        self.task["auto_merge"] = "auto"
        v = {"baseRefName": "main", "headRefOid": a, "baseRefOid": was}
        self.assertIsNone(landing.view_hold(self.task, v, s=self.store), "GitHub's base is where it was decided")
        self.assertEqual(landing.view_hold(self.task, {**v, "baseRefOid": moved}, s=self.store), landing.HELD)
        self.assertEqual(self.task["waits_why"], landing.BASE_COMMIT_MOVED + ".")
        self.assertNotIn("auto_merge", self.task)
        self.assertIsNone(landing.view_hold(self.task, {**v, "baseRefOid": moved}, accept=True, s=self.store),
                          "the person's own Accept")
        # GitHub's base commit not fetched here yet: never fetched at the merge (the task list is held); the tick owes
        # it (vision_hold.fetch_owed) and the merge waits, then holds once its grace is up
        self.task["auto_merge"] = "auto"
        gone = "f" * 40
        self.assertEqual(landing.view_hold(self.task, {**v, "baseRefOid": gone}, s=self.store),
                         vision_hold.fetching(self.task))
        self.assertEqual(self.task["vision_fetch"]["oid"], gone)
        self.assertEqual(self.task["auto_merge"], "auto")
        self.task["vision_fetch"]["since"] -= vision_hold.FETCH_GRACE_MS
        self.assertEqual(landing.view_hold(self.task, {**v, "baseRefOid": gone}, s=self.store), landing.HELD)
        from shepherdr_task import ghbatch, github
        self.assertIn("baseRefOid", ghbatch.PR)
        self.assertIn("baseRefOid", github.VIEW)
        from shepherdr_task import merge_gate   # layer 8: the one merge call asks the gate's list, whose checks hold asks it
        self.assertIn("view_hold(t, v, accept, s)", open(merge_gate.__file__).read())

    def test_the_persons_merge_anyway_binds_to_the_base_it_was_asked_on(self):
        """Review round 1: When review isn't fully green: Ask me. The person's card keeps the base it was asked on; main
        moving in what it touches before their Merge anyway asks again, and the decision they give keeps it."""
        self.use("ask")
        self.round(MUST)
        self.ready()
        ask = self.task["ask"]
        self.assertEqual((ask["landing_base"], bool(ask["landing_base_at"])), ("main", True))
        self.main_commit("login.txt", "another task's change to the same file")
        with self.assertRaises(Fail):
            landing.answer(self.store, self.task, ask["id"], "merge", "", "person")
        self.assertNotIn("landing_decision", self.task)
        self.task.pop("ask")
        self.ready()
        ask = self.task["ask"]
        landing.answer(self.store, self.task, ask["id"], "merge", "", "person")
        self.assertEqual(self.task["landing_decision"]["base_at"], ask["landing_base_at"])

    def test_a_request_asked_before_main_moved_takes_no_answer(self):
        self.must_fix_used()
        self.main_commit("login.txt", "another task's change to the same file")
        with self.assertRaises(Fail):
            self.decide("merge")
        self.assertNotIn("landing_decision", self.task)


class FindingsSayTheirCommit(Base):
    """dmalis/shepherdr#1173 (item 3): a landing decision's findings say the commit their round read, and each line a
    finding names (`path:line`) that a later commit changed is marked with that commit, so its Assistant needn't read
    git log to see a fix after the round."""

    def write_lines(self, lines):
        with open(os.path.join(self.wt, "login.txt"), "w") as f:
            f.write("\n".join(lines) + "\n")
        self.git(self.wt, "commit", "-q", "-am", "edit")
        return self.git(self.wt, "rev-parse", "HEAD")

    def test_each_finding_is_dated_and_marked_when_a_later_commit_changed_its_line(self):
        self.commit("one")
        self.commit("two")
        a = self.round("1. major: login.txt:1 still says one.\n2. major: `login.txt:3` still says three.\n"
                       "Ask me first: none\nVerdict: must fix", "three")
        b = self.write_lines(["ONE", "two", "three"])   # the fix for the first finding, after the round
        self.assertIn("so Shepherdr decides", self.ready())
        q = self.task["ask"]["q"]
        self.assertIn(f"Findings (its round on {a[:7]}; a line a later commit changed is marked): ", q)
        self.assertIn(f"login.txt:1 [changed since, in {b[:7]}] still says one", q)
        self.assertIn("`login.txt:3` still says three", q, "a line nothing changed since: as the reviewer wrote it")
        self.assertNotIn("login.txt:3 [changed", q)

    def test_a_finding_names_the_commit_that_changed_its_line_not_the_files_newest(self):
        """#1173's review: the cited line fixed in one commit, another line of the same file changed in a later one: the
        mark names the fix; a line moved down by an earlier insert is followed to where it went."""
        self.commit("one")
        self.commit("two")
        a = self.round("1. major: login.txt:1 still says one.\n2. major: login.txt:3 still says three.\n"
                       "Ask me first: none\nVerdict: must fix", "three")
        b = self.write_lines(["ONE", "two", "three"])          # the fix for line 1
        self.write_lines(["ONE", "TWO", "three"])              # another line of the same file, later
        d = self.write_lines(["zero", "ONE", "TWO", "THREE"])  # a line added above, then line 3 (now 4) fixed
        self.assertIn("so Shepherdr decides", self.ready())
        q = self.task["ask"]["q"]
        self.assertIn(f"login.txt:1 [changed since, in {b[:7]}] still says one", q)
        self.assertIn(f"login.txt:3 [changed since, in {d[:7]}] still says three", q)

    def test_findings_on_the_commit_asked_for_say_only_their_commit(self):
        a = self.round("1. major: login.txt:1 still says broken.\nAsk me first: none\nVerdict: must fix", "broken")
        self.assertIn("so Shepherdr decides", self.ready())
        q = self.task["ask"]["q"]
        self.assertIn(f"Findings (its round on {a[:7]}): 1. major: login.txt:1 still says broken.", q)
        self.assertNotIn("[changed since", q)


class ToldAsRecorded(Base):
    """dmalis/shepherdr#775: a decision request on a review that never gave a verdict says it wasn't reviewed, with
    each reviewer as Shepherdr recorded it, and offers no landing on it."""

    def test_a_review_with_no_verdict_is_asked_as_not_reviewed(self):
        from shepherdr_task.base import now
        self.round(MUST)                 # the one round, used
        self.commit("the login says fixed")
        # its fix's reviewer ended with no words: no verdict, no round
        self.task["review_launches"].append({"id": "rv-0000000000ff", "agent": "codex", "state": "failed",
                                             "why": "no answer", "at": now(),
                                             "exit": {"ran_s": 41, "status": "its terminal had ended (exit code 0)"}})
        self.assertTrue(review_slots.none_judged(self.task))
        why = self.ready()
        self.assertIn("so Shepherdr decides before ready takes it", why)
        ask = self.task["ask"]
        self.assertIn("no reviewer gave it a verdict, so it wasn't reviewed", ask["q"])
        self.assertIn("Review as Shepherdr recorded it: Codex ended without a verdict (", ask["q"])
        self.assertIn("ran 41 s; Herdr says its terminal had ended (exit code 0)", ask["q"])
        self.assertNotRegex(ask["q"].casefold(), r"\bpassed\b|no findings")
        self.assertEqual(review_slots.unpassed_choices(self.task, ask["choices"]), [], "no choice names a review")


class ADecisionSurvivesARebase(Base):
    """dmalis/shepherdr#832's must-keeps (seen five times, layers 3c, 3d, 4a, 5 and 7): a landing decision made on a
    commit carries over to its rebased copy while the task's own changes are unchanged (a conflict fixed in lines the
    task didn't write keeps it); a changed line of its own asks again. And one review round means one: once the rounds
    are used, ready hands in and the landing decision covers the last fix, never another round. Through the task
    commands (ready, answer, the merge) on a real scratch repo, GitHub as its port's fake (memory_ports.MemoryForge).
    Each test here is a must-keep for layer 8 (#832)."""

    LINES = [f"line {c}" for c in "abcdefghij"]

    def setUp(self):
        super().setUp()
        # the review ledger's own carry-over rule, which the shared harness turns off
        p = mock.patch.object(commands, "carried_over", CARRIED_OVER)
        p.start()
        self.addCleanup(p.stop)
        main = self.store.loc["folder"]
        self.write(main, self.LINES)
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "the app")
        self.git(self.wt, "rebase", "-q", "main")
        self.task["start"] = self.git(self.wt, "rev-parse", "HEAD")

    def write(self, folder, lines):
        with open(os.path.join(folder, "app.txt"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def work(self):
        """The task's own change, its one line after line e, reviewed in its one round: a must-fix left. -> its commit."""
        self.write(self.wt, self.LINES[:5] + ["mine"] + self.LINES[5:])
        return self.round(MUST, "the work")

    def main_moves(self):
        """Another task merges a change to the line right after the task's own: a rebase onto it conflicts."""
        main = self.store.loc["folder"]
        self.write(main, self.LINES[:5] + ["line F"] + self.LINES[6:])
        self.git(main, "commit", "-q", "-am", "another task's change next to it")

    def rebase(self, mine="mine", lines=None):
        """The worker rebases onto main and fixes the conflict keeping both sides (its own line as `mine`; or the file
        as `lines`). -> HEAD."""
        r = subprocess.run(["git", "-C", self.wt, "rebase", "main"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, "the rebase conflicts: the worker fixes it")
        self.write(self.wt, lines or self.LINES[:5] + [mine, "line F"] + self.LINES[6:])
        self.git(self.wt, "add", "app.txt")
        subprocess.run(["git", "-C", self.wt, "-c", "core.editor=true", "rebase", "--continue"], capture_output=True,
                       check=True)
        return self.git(self.wt, "rev-parse", "HEAD")

    def ready_cmd(self):
        """`shepherdr-task ready` as its worker runs it (hand_in.cmd_ready), its pull request #7 open: None when it hands
        in (Ready), else the words it refuses with."""
        from shepherdr_task import github, hand_in, issue_link, merge_guard, pre_ready, rebased_push
        args = argparse.Namespace(id="SHEP-1", json=False, folder=None, summary="Done", details=None, pr=None,
                                  issue=None, vision=None, proof=None, agents_md=None, nothing=False, told=None)
        with contextlib.ExitStack() as stack:
            for obj, name, value in ((hand_in, "own_core_check", lambda: None), (hand_in, "github", lambda s: "o/r"),
                                     (hand_in, "live_agents", lambda key: []), (hand_in, "already_merged", lambda s, t: None),
                                     (hand_in, "collision", lambda *a, **k: None), (hand_in, "unpublished", lambda s, t: None),
                                     (issue_link, "refusal", lambda *a: None), (pre_ready, "refusal", lambda *a: None),
                                     (hand_in, "pr_open", getattr(self, "pr_open", lambda s, t, repo, summary=None: t["pr"])),
                                     (github, "pr_push", lambda *a: None), (github, "gh", lambda *a, **k: (True, "", "")),
                                     (rebased_push, "RETRY_S", 0), (merge_guard, "edited", lambda t: None)):
                stack.enter_context(mock.patch.object(obj, name, value))
            try:
                hand_in.cmd_ready(args)
            except Fail as e:
                return str(e)
        self.assertEqual(self.task["state"], "ready")
        return None

    def merged(self, head):
        """GitHub's merge as Herdr asks it on its own (merge_guard.pr_merge), its pull request at head with its check
        passed, through the GitHub port's fake: -> whether GitHub merged head."""
        from shepherdr_task import issue_link, main_breaks, merge_guard, queue_owed, triage_fix
        from memory_ports import MemoryForge
        v = {"state": "OPEN", "headRefOid": head, "baseRefName": "main", "mergeable": "MERGEABLE",
             "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        forge = MemoryForge(prs=[{"repo": "o/r", **v, "number": 7}])
        with contextlib.ExitStack() as stack:
            for obj, name in ((issue_link, "merge_hold"), (queue_owed, "hold"), (triage_fix, "queue_hold"),
                              (vision_hold, "merge_hold"), (landing, "write"), (main_breaks, "hold")):
                stack.enter_context(mock.patch.object(obj, name, lambda *x, **k: None))
            merge_guard.pr_merge(self.task, head, v=v, s=self.store, call=github_as(lambda: v, []), forge=forge)
        return [m[2] for m in forge.merges] == [head]

    def decided(self):
        """Its work, its one round used with a must-fix left, ready, and its Assistant's Merge: -> the decided commit."""
        a = self.work()
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.assertEqual(self.task["ask"]["landing"], a)
        self.decide("merge")
        self.assertIsNone(self.ready_cmd(), "its Assistant's Merge: ready hands it in")
        return a

    def test_a_rebase_only_head_keeps_its_decision_and_merges(self):
        a = self.decided()
        wid = self.task["ask"]["id"]
        self.main_moves()
        b = self.rebase()
        self.assertNotEqual(a, b)
        self.assertIsNone(self.ready_cmd(), "the same change on the new main: no second decision")
        self.assertEqual(self.task["ask"]["id"], wid, "nothing asked again")
        d = self.task["landing_decision"]
        self.assertEqual((d["head"], d["answer"], d["rebased_from"]), (b, "merge", a),
                         "bound to the rebased commit, naming the one it was made on")
        self.assertEqual(self.policy("checks"), "checks")
        self.assertTrue(self.merged(b), "it merges at the rebased commit once its checks pass")

    def test_an_answer_for_a_commit_is_never_asked_again_for_it(self):
        """Must-keep (other spaces' Assistants, 2026-12-03): its Assistant answered "Out of review rounds" for a commit,
        and was asked again twice for that same commit. Every ready again on it hands in on that answer."""
        a = self.decided()
        wid = self.task["ask"]["id"]
        for _ in range(2):
            self.task["state"] = "running"   # its worker took it up again, and changed nothing
            self.assertIsNone(self.ready_cmd(), "the same commit: its answer stands")
            self.assertEqual(self.task["ask"]["id"], wid, "nothing asked again")
            self.assertEqual(landing.decision(self.store, self.task, a)["answer"], "merge")

    def test_an_answer_after_a_rebase_only_move_is_taken_once(self):
        """Must-keep (other spaces' Assistants, 2026-12-03): a landing answer given after its worker rebased was refused
        twice with "asked for another base", while its worker waited for that answer. Asked at a, rebased to b with its
        own change the same (the carry rule): the answer to that request is taken, its worker's next ready asks nothing
        again, and it merges at b. A rebase that changed a line of its own is still refused, every time."""
        a = self.work()
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        wid = self.task["ask"]["id"]
        self.assertEqual(self.task["ask"]["landing"], a)
        self.main_moves()
        b = self.rebase()
        self.decide("merge")
        self.assertIsNone(self.ready_cmd(), "the same change on the new main: nothing asked again")
        self.assertEqual(self.task["ask"]["id"], wid)
        d = self.task["landing_decision"]
        self.assertEqual((d["head"], d["answer"], d["rebased_from"]), (b, "merge", a))
        self.assertEqual(self.policy("checks"), "checks")
        self.assertTrue(self.merged(b), "it merges at the rebased commit")

    def union(self):
        """app.txt merges with git's union driver; the task replaces line f, and main then replaces that same line:
        the worker's rebase goes through on its own, keeping both lines (a changed patch). -> (a, b)."""
        main = self.store.loc["folder"]
        with open(os.path.join(main, ".gitattributes"), "w") as f:
            f.write("app.txt merge=union\n")
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "union for app.txt")
        self.git(self.wt, "rebase", "-q", "main")
        self.task["start"] = self.git(self.wt, "rev-parse", "HEAD")
        self.write(self.wt, self.LINES[:5] + ["setting=new"] + self.LINES[6:])
        a = self.round(MUST, "the work")
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        return a

    def union_rebase(self):
        main = self.store.loc["folder"]
        self.write(main, self.LINES[:5] + ["setting=main"] + self.LINES[6:])
        self.git(main, "commit", "-q", "-am", "another task sets it too")
        self.git(self.wt, "rebase", "-q", "main")   # union: no conflict, both lines kept
        return self.git(self.wt, "rev-parse", "HEAD")

    def test_a_union_merge_drivers_rebase_never_takes_an_answer(self):
        """Review round 1 (blocker; #832: a merge driver that changes the edit means no carry): asked at a, rebased by
        the union driver to b, which now sets it twice. The answer to a's request is refused, and b is asked again."""
        a = self.union()
        b = self.union_rebase()
        with self.assertRaises(Fail) as e:
            self.decide("merge")
        self.assertIn("another base", str(e.exception))
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.assertEqual(self.task["ask"]["landing"], b)
        self.assertIsNone(landing.decision(self.store, self.task, b), "nothing decided for b before its Assistant is")
        self.assertIsNone(landing.decision(self.store, self.task, a))

    def test_a_union_merge_drivers_rebase_never_carries_a_decision(self):
        a = self.union()
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        b = self.union_rebase()
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd(), "asked again, never carried")
        self.assertEqual(self.task["ask"]["landing"], b)
        self.assertEqual(self.task["landing_decision"]["head"], a)
        self.assertFalse(self.merged(b))

    def test_an_answer_after_a_rebase_that_changed_its_own_line_is_refused(self):
        a = self.work()
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.main_moves()
        b = self.rebase(mine="mine, changed while rebasing")
        for _ in range(2):
            with self.assertRaises(Fail) as e:
                self.decide("merge")
            self.assertIn("another base", str(e.exception))
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd(), "asked again, for b")
        self.assertEqual(self.task["ask"]["landing"], b)
        self.assertIsNone(landing.decision(self.store, self.task, b))

    def test_a_rebase_with_one_changed_line_of_its_own_asks_again(self):
        a = self.decided()
        wid = self.task["ask"]["id"]
        self.main_moves()
        b = self.rebase(mine="mine, changed while rebasing")
        why = self.ready_cmd()
        self.assertIn("so Shepherdr decides before ready takes it", why)
        self.assertNotEqual(self.task["ask"]["id"], wid, "a new request")
        self.assertEqual(self.task["ask"]["landing"], b)
        self.assertIsNone(landing.decision(self.store, self.task, b))
        self.assertEqual(self.task["landing_decision"]["head"], a, "the old decision stays on the commit it was made on")
        self.assertFalse(self.merged(b), "nothing merges it before its Assistant decides again")

    def test_its_approved_line_moved_while_fixing_the_conflict_asks_again(self):
        # review round 1: the same added line elsewhere in the file is another change, though its lines are the same
        self.decided()
        self.main_moves()
        b = self.rebase(lines=self.LINES[:5] + ["line F"] + self.LINES[6:8] + ["mine"] + self.LINES[8:])
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.assertEqual(self.task["ask"]["landing"], b)
        self.assertFalse(self.merged(b))

    def test_a_line_changed_while_rebasing_then_put_back_by_a_commit_asks_again(self):
        # review round 1: the same end result through a commit more is no rebase only
        self.decided()
        self.main_moves()
        self.rebase(mine="mine, changed while rebasing")
        self.write(self.wt, self.LINES[:5] + ["mine", "line F"] + self.LINES[6:])
        self.git(self.wt, "commit", "-q", "-am", "put it back")   # only that line: its whole change as decided again
        c = self.git(self.wt, "rev-parse", "HEAD")
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.assertEqual(self.task["ask"]["landing"], c)
        self.assertFalse(self.merged(c))

    def test_a_new_commit_of_its_own_after_a_rebase_asks_again(self):
        self.decided()
        self.main_moves()
        self.rebase()
        with open(os.path.join(self.wt, "app.txt"), "a") as f:
            f.write("one more line of its own\n")
        c = self.commit("one more change")
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.assertEqual(self.task["ask"]["landing"], c)

    def test_with_its_rounds_used_ready_hands_in_and_asks_for_its_landing_once(self):
        for merge in ("checks", "decides"):   # this repo's Merge (on its own when checks pass), then Your Assistant decides
            with self.subTest(merge=merge):
                self.setUp()
                self.settings({"merge": merge})
                self.work()
                with open(os.path.join(self.wt, "app.txt"), "a") as f:
                    f.write("the last fix\n")
                fix = self.commit("the last fix, after the one round")
                launches = len(self.task["review_launches"])
                why = self.ready_cmd()
                if merge == "checks":
                    self.assertIn("so Shepherdr decides before ready takes it", why)
                    self.assertIn("don't ask for a round", why)
                else:
                    self.assertIsNone(why, "ready hands it in; its decision opens once its checks finish")
                    self.assertEqual(self.task["state"], "ready")
                    self.checks_passed()
                ask = self.task["ask"]
                self.assertEqual(ask["landing"], fix, "its landing decision covers the last fix")
                self.assertNotIn("isn't reviewed", why or "")
                self.decide("merge")
                self.assertIsNone(self.ready_cmd(), "its answer: ready hands it in")
                if merge == "decides":
                    self.assertIsNone(self.checks_passed(), "asked once: nothing asked again")
                self.assertEqual(self.task["ask"]["id"], ask["id"], "asked once")
                self.assertEqual(len(self.task["review_launches"]), launches, "never another round")
                self.assertEqual(len(self.task["reviews"]), 1)
                self.assertTrue(self.merged(fix))

    def checks_passed(self):
        """The tick's read of its pull request, its checks passed at its head (tick.py -> landing.checks_done)."""
        v = {"state": "OPEN", "headRefOid": self.task["head"],
             "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        self.task["pr"].update(checks="passed", checks_at={"head": self.task["head"]})
        return landing.checks_done(self.store, self.task, v, "passed")

    def test_under_shepherdrs_default_a_rebase_keeps_its_decision_through_the_checks(self):
        self.settings({"merge": "decides"})   # Merge: Your Assistant decides, set
        a = self.work()
        self.assertIsNone(self.ready_cmd())
        ask = self.checks_passed()
        self.assertEqual(ask["landing"], a)
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        self.main_moves()
        b = self.rebase()
        self.assertIsNone(self.ready_cmd())
        self.assertIsNone(self.checks_passed(), "its checks on the rebased commit ask nothing again")
        self.assertEqual(self.task["ask"]["id"], ask["id"])
        self.assertEqual(self.policy("decides"), "checks")
        self.assertTrue(self.merged(b))

    def main_moves_far(self):
        """Another task merges a change to the file's first line, far from the task's own: git merges both cleanly."""
        main = self.store.loc["folder"]
        self.write(main, ["line A"] + self.LINES[1:])
        self.git(main, "commit", "-q", "-am", "another task's change in the same file, far from it")
        return self.git(main, "rev-parse", "HEAD")

    def test_main_moving_cleanly_in_its_file_keeps_its_decision_through_every_merge(self):
        """dmalis/shepherdr#1173 (items 1 and 2): Merge is Your Assistant decides; its Assistant decided, and then
        another task merged into main, in a file this change touches but with no conflict. The same commit's checks
        and its ready ask nothing again, its merge isn't held for the moved base, and once Herdr rebases it the
        decision carries to the rebased commit. A conflicting move still asks again (AtEveryMergePoint)."""
        self.settings({"merge": "decides"})
        a = self.work()
        self.assertIsNone(self.ready_cmd())
        ask = self.checks_passed()
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        for n in range(2):   # two merges to main, one after the other
            on = self.main_moves_far() if n == 0 else self.main_commit_elsewhere_too()
            self.assertIsNone(self.checks_passed(), "the same commit's checks ask nothing again")
            self.assertIsNone(self.ready_cmd(), "ready on the same commit asks nothing again")
            self.assertEqual(self.task["ask"]["id"], ask["id"], "never asked again")
            v = {"baseRefName": "main", "headRefOid": a, "baseRefOid": on,
                 "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
            self.assertIsNone(landing.view_hold(self.task, v, s=self.store), "the merge isn't held for the moved base")
        self.assertEqual(self.policy("decides"), "checks")
        self.git(self.wt, "rebase", "-q", "main")   # Herdr's own clean rebase (land_line.bring_up)
        b = self.head()
        self.task.setdefault("moved_heads", []).append({"from": a, "to": b})   # as stack.rebase_branch records it
        self.assertNotEqual(a, b)
        self.assertIsNone(self.checks_passed(), "the rebased commit's checks ask nothing again")
        self.assertEqual(self.task["ask"]["id"], ask["id"])
        self.assertTrue(self.merged(b))

    def test_a_rebase_that_skips_a_commit_main_already_has_keeps_its_decision(self):
        """#1173's review: the task changed line c to C, then C to C2; main landed the same c to C on its own. Its
        decision stands on main's move (git lands the very edit) and through `git rebase main`, which drops the commit
        main already has and replays the second: one commit fewer, the same change."""
        self.write(self.wt, self.LINES[:2] + ["line C"] + self.LINES[3:])
        self.git(self.wt, "commit", "-q", "-am", "line c to C")
        self.write(self.wt, self.LINES[:2] + ["line C2"] + self.LINES[3:])
        a = self.round(MUST, "line C to C2")
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        wid = self.task["ask"]["id"]
        main = self.store.loc["folder"]
        self.write(main, self.LINES[:2] + ["line C"] + self.LINES[3:])
        self.git(main, "commit", "-q", "-am", "the same c to C, landed on its own")
        self.assertIsNone(self.ready_cmd(), "main's move lands the same change: nothing asked again")
        self.git(self.wt, "rebase", "-q", "main")
        b = self.head()
        self.assertEqual(self.git(self.wt, "rev-list", "--count", "main..HEAD"), "1", "the rebase dropped one commit")
        self.assertIsNone(self.ready_cmd(), "the rebased commit: nothing asked again")
        self.assertEqual(self.task["ask"]["id"], wid)
        d = self.task["landing_decision"]
        self.assertEqual((d["head"], d["rebased_from"]), (b, a))
        self.assertEqual(self.policy("checks"), "checks")
        self.assertTrue(self.merged(b))

    def test_a_rebase_that_drops_a_commit_of_its_own_change_asks_again(self):
        """The other side of it: a commit that main doesn't have, left out while rebasing, is a change of its own."""
        self.write(self.wt, self.LINES[:2] + ["line C"] + self.LINES[3:])
        self.git(self.wt, "commit", "-q", "-am", "line c to C")
        self.write(self.wt, self.LINES[:2] + ["line C"] + self.LINES[3:7] + ["line H"] + self.LINES[8:])
        a = self.round(MUST, "line h to H")
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        self.main_moves_far()
        self.git(self.wt, "rebase", "-q", "--onto", "main", "HEAD~1")   # its first commit left out
        self.assertNotEqual(self.head(), a)
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())

    def main_commit_elsewhere_too(self):
        """A second merge to main, in the same file and another: still no conflict with the task's line."""
        main = self.store.loc["folder"]
        self.write(main, ["line A"] + self.LINES[1:9] + ["line J"])
        with open(os.path.join(main, "other.txt"), "w") as f:
            f.write("elsewhere\n")
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "a third task's change")
        return self.git(main, "rev-parse", "HEAD")

    def test_main_moving_cleanly_keeps_a_not_green_decision_at_ready(self):
        """dmalis/shepherdr#1173 (item 2): When review isn't fully green: Shepherdr decides, Merge on its own when
        checks pass. Its Assistant answered for the commit; main then moved cleanly in its file: ready on that same
        commit hands in on that answer, never asking again."""
        a = self.decided()
        wid = self.task["ask"]["id"]
        self.main_moves_far()
        self.assertIsNone(self.ready_cmd(), "the same commit: no second decision")
        self.assertEqual(self.task["ask"]["id"], wid)
        self.assertEqual(self.task["landing_decision"]["head"], a)

    def test_the_persons_merge_anyway_still_asks_again_when_main_moves_in_its_file(self):
        """dmalis/shepherdr#1173 keeps #923: the person's own answer binds its commit and the base it was given on; a
        move in what it touches asks again, conflict or not."""
        self.use("ask")
        self.work()
        self.ready_cmd()
        ask = self.task["ask"]
        self.main_moves_far()
        with self.assertRaises(Fail):
            landing.answer(self.store, self.task, ask["id"], "merge", "", "person")

    def test_the_persons_own_answer_is_never_carried(self):
        self.use("ask")   # When review isn't fully green: Ask me (the person's card)
        a = self.work()
        self.assertIn("waits for the person at ready", self.ready_cmd())
        landing.answer(self.store, self.task, self.task["ask"]["id"], "merge", "", "person")
        self.assertIsNone(self.ready_cmd())
        self.main_moves()
        b = self.rebase()
        self.assertIsNone(landing.decision(self.store, self.task, b), "the person's Merge anyway binds its own commit")
        self.assertIn("waits for the person at ready", self.ready_cmd())
        self.assertEqual(self.task["landing_decision"]["head"], a)

    def merge_anyway(self):
        """The person's Merge anyway (When review isn't fully green: Ask me) on the task's work: -> its commit."""
        self.use("ask")
        a = self.work()
        self.assertIn("waits for the person at ready", self.ready_cmd())
        landing.answer(self.store, self.task, self.task["ask"]["id"], "merge", "", "person")
        self.assertIsNone(self.ready_cmd())
        return a

    def test_the_persons_merge_anyway_never_carries_over_a_clean_rebase(self):
        # a rebase onto a main that moved in another file: the review ledger carries its round over, never their yes
        a = self.merge_anyway()
        main = self.store.loc["folder"]
        with open(os.path.join(main, "other.txt"), "w") as f:
            f.write("another task's file\n")
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "another task's change elsewhere")
        self.git(self.wt, "rebase", "-q", "main")
        b = self.git(self.wt, "rev-parse", "HEAD")
        self.assertNotEqual(a, b)
        self.assertIsNone(landing.decision(self.store, self.task, b), "their Merge anyway binds its exact commit")
        self.assertIn("waits for the person at ready", self.ready_cmd())
        self.assertFalse(self.merged(b))

    def test_the_persons_merge_anyway_never_carries_over_shepherdrs_own_restack(self):
        a = self.merge_anyway()
        self.write(self.wt, self.LINES[:5] + ["mine", "restacked"] + self.LINES[5:])
        b = self.commit("Shepherdr's own restack of it")
        self.task.setdefault("moved_heads", []).append({"from": a, "to": b})   # review_ledger.moved_reviewed reads it
        self.assertIsNone(landing.decision(self.store, self.task, b), "their Merge anyway binds its exact commit")
        self.assertFalse(self.merged(b))


class AStaleDecisionGoesBackToTheAssistant(Base):
    """Layer 8 (dmalis/shepherdr#832): at the merge, the Assistant's landing decision no longer speaks for the task's
    commit and base (main moved in what the change touches). With Who decides leaving the task's questions to its
    Assistant, its Assistant is asked again (a new landing wait, as ready opens it, for that commit and base), never a
    card for the developer; their own holds (Ask me first) and Who decides: the person still wait for their Accept.
    Through ready, answer and the merge, on a real scratch repo with the GitHub port's fake (ADecisionSurvivesARebase's
    helpers, reused as class attributes so its tests don't run twice)."""

    _r = ADecisionSurvivesARebase
    LINES, write, work, main_moves, rebase, ready_cmd, merged, decided = (
        _r.LINES, _r.write, _r.work, _r.main_moves, _r.rebase, _r.ready_cmd, _r.merged, _r.decided)
    del _r

    def setUp(self):
        super().setUp()
        p = mock.patch.object(commands, "carried_over", CARRIED_OVER)
        p.start()
        self.addCleanup(p.stop)
        main = self.store.loc["folder"]
        self.write(main, self.LINES)
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "the app")
        self.git(self.wt, "rebase", "-q", "main")
        self.task["start"] = self.git(self.wt, "rev-parse", "HEAD")
        self.who_decides("assistant")

    def who_decides(self, who):
        """What its brief said of Who decides (who_decides.brief_words keeps it on the task)."""
        self.task["brief_decides"] = {"value": who, "by": "repo"}

    def test_main_moving_under_a_decided_task_asks_its_assistant_again_never_the_developer(self):
        a = self.decided()
        old = self.task["ask"]["id"]
        self.main_moves()   # another task's change in its file: what was decided isn't what merges now
        self.assertFalse(self.merged(a), "nothing merges on a decision that no longer speaks for it")
        ask = self.task["ask"]
        self.assertNotEqual(ask["id"], old, "a new landing wait")
        self.assertEqual((ask["landing"], ask["landing_base"]), (a, "main"), "for the commit and base it covers now")
        self.assertEqual(ask["landing_base_at"], self.git(self.store.loc["folder"], "rev-parse", "main"))
        self.assertFalse(ask.get("person"), "its Assistant's to answer")
        self.assertIsNone(ask.get("outcome"))
        self.assertEqual(self.task["state"], "running", "Working while its Assistant decides, as ready's request is")
        self.assertNotIn("waits_why", self.task, "no card for the developer")
        self.assertNotIn("auto_merge", self.task)
        # its Assistant's answer, then its worker's ready: it merges on its own once its checks pass
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        self.assertEqual(self.task["ask"]["id"], ask["id"], "asked once")
        self.assertTrue(self.merged(a))

    def test_under_ask_me_first_it_still_waits_for_the_developers_accept(self):
        self.use("decides", ["billing"])
        self.write(self.wt, self.LINES[:5] + ["mine"] + self.LINES[5:])
        a = self.round(MUST.replace("Ask me first: none", "Ask me first: billing"), "the work")
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        old = self.task["ask"]["id"]
        self.main_moves()
        self.assertFalse(self.merged(a))
        self.assertEqual(self.task["ask"]["id"], old, "its Assistant isn't asked: the hold is the developer's")
        self.assertEqual(self.task["state"], "ready")
        self.assertTrue(self.task["waits_why"].startswith("Waits for you"), self.task["waits_why"])

    def test_with_who_decides_the_person_it_waits_for_the_developers_accept(self):
        self.who_decides("person")
        a = self.decided()
        old = self.task["ask"]["id"]
        self.main_moves()
        self.assertFalse(self.merged(a))
        self.assertEqual(self.task["ask"]["id"], old)
        self.assertEqual(self.task["state"], "ready")
        self.assertEqual(self.task["waits_why"], landing.UNBOUND + ".")

    def test_a_rebase_only_head_merges_on_the_carried_decision(self):
        a = self.decided()
        old = self.task["ask"]["id"]
        self.main_moves()
        b = self.rebase()
        self.assertIsNone(self.ready_cmd(), "the same change on the new main: nothing asked again")
        self.assertEqual(self.task["ask"]["id"], old)
        self.assertEqual(self.task["landing_decision"]["rebased_from"], a)
        self.assertTrue(self.merged(b))


class ARedMainAcceptIsItsOwnKind(Base):
    """Layer 8 (dmalis/shepherdr#832, #934's must-keep): the Accept a red base offers (base_wait.accept: only that red
    base holds a task whose own checks pass) is its own kind (accept --red-main <commit>, service/actions.ts's
    redMain). Before it records anything, the commit and branch it was offered for, and every other hold, are read
    again: a click never clears a hold the developer wasn't shown. Recorded, it passes the red base only; a hold added
    after it still holds its merge. Through merge_gate.cmd_accept and the one merge call (LandingDecisionStaysAnswerable's
    helpers, as class attributes)."""
    _l = LandingDecisionStaysAnswerable
    accept, merge = _l.accept, _l.merge
    del _l
    RED = "Waits: main is red since 10:20 (Check failed)."
    state = "red"   # main's state as main_breaks.look reads it at the merge

    def setUp(self):
        super().setUp()
        from shepherdr_task import agents, main_breaks
        live = mock.patch.object(agents, "live_agents", lambda key: [])
        live.start()
        self.addCleanup(live.stop)
        self.round(NONE)
        self.assertIsNone(self.ready())
        self.assertEqual(self.policy("checks"), "checks")
        self.task.update(state="ready", ready_at=1, auto_merge="checks")
        self.a = self.task["head"]
        # what the Merge gate kept at its last merge try: only main, red, holds it, and its Accept is offered
        self.task["base_wait"] = {"line": self.RED, "base": "main", "state": "red",
                                  "accept": {"head": self.a, "words": main_breaks.accept_words("main")}}

    def red(self, s, t, base=None, head=None, own_green=False):
        """main_breaks.hold while main is red: only the person's own Accept of the commit passes it (its bypass)."""
        from shepherdr_task import main_breaks
        return None if main_breaks.bypass(t, head, self.state) else self.RED

    def view(self):
        return {"state": "OPEN", "headRefOid": self.a, "baseRefName": "main", "mergeable": "MERGEABLE",
                "mergeStateStatus": "CLEAN",
                "statusCheckRollup": [{"name": "Check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}

    def red_accept(self, red_main=None, into="main", old_card=False):
        """The developer's click on the red base's Accept (service/actions.ts redMain): -> whether GitHub was asked to
        merge it. A refusal (nothing accepted) is kept as self.said: what their card says."""
        self.said = None
        try:
            return self.accept(self.view(), commit=self.a, into=into, card=True,
                               red_main=None if old_card else red_main or self.a, base_hold=self.red)
        except Fail as e:
            self.said = str(e)
            return False

    def refused(self, why):
        self.assertIn("isn't accepted", self.said or "", why)
        self.assertIn("Look at its card again", self.said)
        self.assertNotIn("landing_accepted", self.task, why)
        self.assertEqual(self.task["state"], "ready")
        self.assertNotIn("landings", self.task)

    def test_it_merges_while_main_is_red(self):
        self.assertTrue(self.red_accept(), "the offered commit lands, its red base passed on the developer's word")
        self.assertEqual(self.task["landings"][-1]["head"], self.a)

    def test_a_hold_its_card_didnt_show_refuses_it(self):
        from shepherdr_task import merge_gate
        holds = {"On hold": lambda: self.task.update(on_hold={"why": "the refund rules", "head": self.a, "at": 1}),
                 "Ask me first": lambda: self.task.update(landing_held={"head": self.a, "why": landing.ASKED + ": billing."}),
                 "proof": lambda: setattr(self, "proof", True),
                 "Merge: Ask me first": lambda: self.settings({"merge": "ask"})}
        for name, add in holds.items():
            with self.subTest(hold=name):
                saved = {k: self.task.get(k) for k in ("on_hold", "landing_held")}
                add()
                with mock.patch.object(merge_gate, "tell", lambda *x, **k: ("w1", False)):
                    self.assertFalse(self.red_accept(), "nothing merges")
                self.refused(f"{name} holds it: nothing accepted")
                for k, v in saved.items():
                    self.task.pop(k, None) if v is None else self.task.update({k: v})
                self.proof = None
                self.settings({"merge": "checks"})
        self.assertTrue(self.red_accept(), "with only the red base holding it, it lands")

    def test_another_commit_than_the_one_offered_is_refused(self):
        self.assertFalse(self.red_accept(red_main="0" * 40))
        self.refused("the commit its red base's Accept offered isn't the one named")
        self.task["base_wait"]["accept"]["head"] = "b" * 40   # offered for an older hand-in
        self.assertFalse(self.red_accept())
        self.refused("the offer is for another commit than the task's now")
        self.task["base_wait"].pop("accept")   # not offered now (its own checks run again, or another hold holds)
        self.assertFalse(self.red_accept())
        self.refused("no red-main Accept is offered now")

    def test_another_destination_than_the_one_offered_is_refused(self):
        self.task["base_wait"]["base"] = "release"   # the red base it was offered for isn't the one its card merges into
        self.assertFalse(self.red_accept())
        self.refused("offered for another branch")

    def test_a_hold_added_after_it_still_holds_its_merge(self):
        # accepted while its checks run again: the scheduler's retry merges it later
        self.task["landing_accepted"] = {"head": self.a, "base": "main", "only": landing.RED_MAIN}
        self.task["merge_by"] = "person"
        self.task["on_hold"] = {"why": "the refund rules", "head": self.a, "at": 1}   # its Assistant's hold, since
        self.assertFalse(self.merge(self.a, v=self.view()), "its On hold holds: the red base's Accept passes only that")
        self.assertIn("on_hold", self.task)
        self.assertFalse(landing.accepted(self.task, self.a), "no Accept of what it holds for")

    def scoped(self):
        """Its red base's Accept, kept while its checks run again: the scheduler's retry merges it later."""
        self.task.update(landing_accepted={"head": self.a, "base": "main", "only": landing.RED_MAIN}, merge_by="person")

    def retried(self):
        """The scheduler's retry of its merge, main as self.state says: -> whether GitHub was asked to merge it."""
        from shepherdr_task import issue_link, merge_guard, queue_owed, triage_fix
        calls = []
        with contextlib.ExitStack() as stack:
            for obj, name in ((issue_link, "merge_hold"), (queue_owed, "hold"), (triage_fix, "queue_hold"),
                              (vision_hold, "merge_hold"), (landing, "write")):
                stack.enter_context(mock.patch.object(obj, name, lambda *x, **k: None))
            stack.enter_context(mock.patch("shepherdr_task.main_breaks.hold", self.red))
            merge_guard.pr_merge(self.task, self.a, v=self.view(), s=self.store, call=github_as(self.view, calls))
        return any(c[:2] == ("pr", "merge") for c in calls)

    def test_its_retry_reads_the_developers_holds_again(self):
        # review round 1: Merge changed to Ask the developer first after the Accept: its retry merges nothing
        self.scoped()
        self.settings({"merge": "ask"})
        self.assertFalse(self.retried())
        self.assertTrue(self.task["waits_why"].startswith("Waits for you to merge it"), self.task["waits_why"])
        self.settings({"merge": "checks"})
        self.assertTrue(self.retried(), "with only its red base holding it, the retry lands it")

    def test_it_passes_only_a_red_base(self):
        # review round 1: main's CI running, missing or unreadable since the offer: it waits like any merge
        self.scoped()
        for state in ("running", "missing", "unknown"):
            with self.subTest(state=state):
                self.state = state
                self.assertFalse(self.retried())
        self.state = "red"
        self.assertTrue(self.retried())

    def test_an_older_cards_accept_never_clears_a_hold_its_red_main_card_didnt_show(self):
        # review round 1: an app from before this sends only the card's commit and branch, no red kind
        from shepherdr_task import merge_gate
        self.task["on_hold"] = {"why": "the refund rules", "head": self.a, "at": 1}
        with mock.patch.object(merge_gate, "tell", lambda *x, **k: ("w1", False)):
            self.assertFalse(self.red_accept(old_card=True))
        self.refused("its On hold was never shown on the red-main card")
        self.assertIn("on_hold", self.task)


class ATargetedFixComesBack(Base):
    """dmalis/shepherdr#1037's must-keeps (a task in another space, 2026-12-04): after its Assistant's `--land fix` on
    commit a, the next commit is the fix, whatever it holds (code, docs only, `[skip ci]`, or no change at all, only
    the checks' results in its message). Ready asks its Assistant again on it, once, and never says the targeted-fix
    words for it. Through `shepherdr-task ready` on a real scratch repo, the review ledger's own carry-over rule on
    (ADecisionSurvivesARebase's helpers, reused as class attributes so its tests don't run twice)."""

    _r = ADecisionSurvivesARebase
    LINES, write, work, ready_cmd, merged = _r.LINES, _r.write, _r.work, _r.ready_cmd, _r.merged
    del _r

    def setUp(self):
        super().setUp()
        p = mock.patch.object(commands, "carried_over", CARRIED_OVER)
        p.start()
        self.addCleanup(p.stop)
        main = self.store.loc["folder"]
        self.write(main, self.LINES)
        self.git(main, "add", "-A")
        self.git(main, "commit", "-q", "-m", "the app")
        self.git(self.wt, "rebase", "-q", "main")
        self.task["start"] = self.git(self.wt, "rev-parse", "HEAD")

    def fix_asked(self, words="Run the checks on the final commit and put their results in the PR body"):
        """Its work, its one round used with a must-fix left, ready, and its Assistant's one targeted fix. -> a."""
        a = self.work()
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.assertIn("one targeted fix", self.decide("fix", words))
        self.task["ask"]["outcome"] = {"how": "answered", "at": 1}   # as the answer command closes it
        self.assertIn("asked for one targeted fix on", self.ready_cmd(), "nothing committed yet: its fix first")
        return a

    def comes_back(self, a, b):
        """ready on the fix b: its Assistant asked again, once, for b; then its Merge hands it in and it merges."""
        self.assertNotEqual(a, b)
        for _ in range(2):
            why = self.ready_cmd()
            self.assertNotIn("targeted fix on", why, "the fix is made: never its words again")
            self.assertIn("so Shepherdr decides before ready takes it", why)
        ask = self.task["ask"]
        self.assertEqual(ask["landing"], b)
        self.assertIn("the one targeted fix asked for on", ask["q"])
        self.decide("merge")
        self.assertIsNone(self.ready_cmd(), "its Assistant's Merge: ready hands it in")
        self.assertEqual(self.task["ask"]["id"], ask["id"], "asked once")
        self.assertTrue(self.merged(b))

    def side(self, path, words, *more):
        full = os.path.join(self.wt, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a") as f:
            f.write(words + "\n")
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", words, *more)
        return self.git(self.wt, "rev-parse", "HEAD")

    def test_a_fix_in_code_comes_back(self):
        a = self.fix_asked()
        self.comes_back(a, self.commit("the one fix"))

    def test_a_docs_only_fix_with_skip_ci_comes_back(self):
        a = self.fix_asked()
        self.comes_back(a, self.side("docs/checks.md", "check-fast passed; gate green [skip ci]"))

    def test_a_fix_that_changes_no_file_comes_back(self):
        """The live case: the fix only ran the checks, and its commit records their results in its message (the same
        tree as a). Its own changes against main are a's, which the review ledger's carry-over rule counts as a's."""
        a = self.fix_asked()
        self.git(self.wt, "commit", "-q", "--allow-empty", "-m", "record the checks on a [skip ci]")
        self.comes_back(a, self.git(self.wt, "rev-parse", "HEAD"))

    def test_a_fix_made_before_its_pull_request_opens_it(self):
        """No pull request yet, and the fix's words name its body: ready opens it once its Assistant lands the fix."""
        self.task.pop("pr")
        opened = []

        def pr_open(s, t, repo, summary=None):
            opened.append(t["head"])
            t["pr"] = {"number": 7, "repo": "o/r", "url": "u7", "base": "main"}
            return t["pr"]
        self.pr_open = pr_open   # ready_cmd's pull request: opened by ready here
        a = self.fix_asked()
        self.assertEqual(opened, [], "nothing opened while it waits")
        self.git(self.wt, "commit", "-q", "--allow-empty", "-m", "results for the PR body")
        b = self.git(self.wt, "rev-parse", "HEAD")
        self.assertIn("so Shepherdr decides before ready takes it", self.ready_cmd())
        self.decide("merge")
        self.assertIsNone(self.ready_cmd())
        self.assertNotEqual(a, b)
        self.assertEqual(opened, [b], "opened for the fix")

    def test_a_task_stuck_this_way_is_unstuck_by_its_next_ready(self):
        """Its record as the live case kept it (the decision fix on a, its head the fix since): nothing edited by hand."""
        a = self.fix_asked()
        self.git(self.wt, "commit", "-q", "--allow-empty", "-m", "record the checks on a [skip ci]")
        b = self.git(self.wt, "rev-parse", "HEAD")
        self.task["head"] = b   # a ready on b already refused, before this fix
        self.assertEqual((self.task["landing_decision"]["head"], self.task["landing_decision"]["answer"]), (a, "fix"))
        self.comes_back(a, b)


class NoGitHubChecksWords(unittest.TestCase):
    """dmalis/shepherdr#1171: a decision request in a repo with no GitHub checks at all (github.no_checks) promises no
    merge a wait for checks that never come; one where GitHub can't say, or checks were read, says what it always did."""

    def test_none_read_in_a_repo_without_github_checks_promises_no_wait(self):
        t = {"pr": {"repo": "o/r", "number": 7}}
        with mock.patch("shepherdr_task.github.no_checks", lambda repo: "GitHub Actions is off for it"):
            words = landing.checks_words(t, "a" * 40, landing.no_checks_of(None, t))
        self.assertTrue(words.startswith("none: its repo has no GitHub checks (GitHub Actions is off for it), so no "
                                         "GitHub check will run"), words)
        self.assertNotIn("waits for all of them", words)

    def test_where_github_cant_say_the_wait_is_still_named(self):
        t = {"pr": {"repo": "o/r", "number": 7}}
        with mock.patch("shepherdr_task.github.no_checks", lambda repo: None):
            words = landing.checks_words(t, "a" * 40, landing.no_checks_of(None, t))
        self.assertIn("a merge on this decision waits for all of them to finish", words)

    def test_before_its_first_pull_request_its_folders_repo_is_asked(self):
        """A decision ready opens before its pull request (review isn't fully green): the folder's repo on GitHub."""
        t = {"title": "Add neg"}
        asked = []
        with mock.patch("shepherdr_task.github.github", lambda s: "o/r"), \
                mock.patch("shepherdr_task.github.no_checks", lambda repo: asked.append(repo) or "GitHub Actions is off for it"):
            words = landing.checks_words(t, "a" * 40, landing.no_checks_of(object(), t))
        self.assertEqual(asked, ["o/r"])
        self.assertTrue(words.startswith("none: its repo has no GitHub checks (GitHub Actions is off for it)"), words)
        with mock.patch("shepherdr_task.github.github", lambda s: None):
            self.assertIsNone(landing.no_checks_of(object(), t), "no repo on GitHub: nothing asked")

    def test_checks_read_are_said_as_read_without_asking_github_again(self):
        t = {"pr": {"repo": "o/r", "number": 7, "checks": "passing", "checks_at": {"head": "a" * 40}}}
        with mock.patch("shepherdr_task.github.no_checks", lambda repo: self.fail("GitHub asked again")):
            self.assertIsNone(landing.no_checks_of(None, t))
        self.assertEqual(landing.checks_words(t, "a" * 40, None), "passing on aaaaaaa")

if __name__ == "__main__":
    unittest.main()
