"""Layer 8b, the Merge gate's foundations (dmalis/shepherdr#832, docs/specs/layers/8-the-review-ledger.md, "The gate"):
`merge_gate.decide`, the holds as one ordered list, and the must-keeps this part carries (#923's three open approval
paths, #934's red-main fix, #913's missing run).

test_landing's throwaway git repo, fake hc and GitHub fake are reused (its classes' helpers as class attributes, never
subclassed, so their own tests don't run twice). gh is always a fake; nothing starts or reads a real agent."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import contextlib
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import landing  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
import test_landing  # noqa: E402  (its classes reused below, never imported by name: they would run here too)

NONE = test_landing.NONE


class _Gate(test_landing.Base):
    """OneHeadOneDestination's helpers (the real Accept, the scheduler's pass, GitHub's view) without its tests."""
    _o = test_landing.OneHeadOneDestination
    view, handed_in, accept, scheduler, pending, local, ended = _o.view, _o.handed_in, _o.accept, _o.scheduler, \
        _o.pending, _o.local, _o.ended
    rebased_merge, extra_tree = _o.rebased_merge, _o.extra_tree
    DONE = _o.DONE
    del _o

    def setUp(self):
        super().setUp()
        self.rounds = 2
        self.settings({})
        from shepherdr_task import agents
        live = mock.patch.object(agents, "live_agents", lambda key: [])
        live.start()
        self.addCleanup(live.stop)

    def read(self, v):
        """The scheduler's own read of its pull request (tick.facts, not faked), GitHub showing v."""
        from shepherdr_task import ghbatch, tick
        self.task["pr"]["checked"] = 0
        with mock.patch.object(tick, "answer", lambda *x: v), mock.patch.object(ghbatch, "asked", lambda *x: True), \
                mock.patch.object(tick, "pr_view", lambda t: v), mock.patch.object(tick, "live_agents", lambda k: []):
            tick.facts(self.store, self.task, {"done": [], "attention": [], "started": []})

    def gone(self):
        """The Accept and every merge it asked for are over (OneHeadOneDestination.ended, without the state)."""
        for k in ("landing_accepted", "merge_asked", "auto_merge", "dequeued", "merge_requested", "merge_queued"):
            self.assertNotIn(k, self.task, k)


class AnAcceptBindsTheCheckedCommit(_Gate):
    """#923's three paths older than the Accept-binding change (its PR #930's landing record, Codex's check of its last
    fix). Each is a must-keep of layer 8 (#832)."""

    def test_an_older_local_accept_fast_forwards_to_exactly_the_commit_it_checked(self):
        """1. An older task's Accept here checks its branch (refs/heads) and fast-forwards to exactly that commit: a tag
        named like its branch never counts, and a commit made after the check never lands on it."""
        for raced in (False, True):
            with self.subTest(raced=raced), contextlib.ExitStack() as stack:
                self.setUp()
                self.local(stack)
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v")   # an older task: no landing record of its own
                main = self.store.loc["folder"]
                # a tag named like its branch, on another's work on top of a
                other = self.git(main, "commit-tree", "-p", a, "-m", "another's", self.git(main, "rev-parse", f"{a}^{{tree}}"))
                self.git(main, "tag", self.task["branch"], other)
                from shepherdr_task import merge_gate
                read = merge_gate.branch_tip

                def tip(s, t):   # raced: its agent commits right after the Accept read its branch
                    at = read(s, t)
                    if raced and not getattr(self, "_raced", False):
                        self._raced = True
                        self.commit("raced in after the check")
                    return at
                self._raced = False
                was = self.git(main, "rev-parse", "refs/heads/main")
                stack.enter_context(mock.patch.object(merge_gate, "branch_tip", tip))
                with contextlib.suppress(Fail):
                    self.accept(None)
                landed = self.git(main, "rev-parse", "refs/heads/main")
                self.assertNotEqual(landed, other, "a tag named like its branch never lands")
                if raced:
                    self.assertEqual(landed, was, "nothing merged here past the commit it checked")
                    self.assertNotEqual(self.task["state"], "done", "its agent merges it: the commit it checked moved")
                else:
                    self.assertEqual(landed, a, "exactly the commit it checked")

    def test_a_merge_refusals_reread_of_another_head_ends_the_accept(self):
        """2. GitHub refuses the Accept's merge of a, and its reread shows b (pushed meanwhile): the Accept and the merge
        it asked for end, nothing goes to its worker as a failure, and no later pass merges b on it."""
        from shepherdr_task import github_port
        for older in (False, True):
            with self.subTest(older=older):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                v = self.view(a)
                b = "b" * 40
                real = github_port.GhCli.merge

                def merge(port, *x, **k):
                    out = real(port, *x, **k)
                    v["headRefOid"] = b   # GitHub at b when the merge is read again
                    return out
                with mock.patch.object(github_port.GhCli, "merge", merge):
                    self.assertFalse(self.accept(v, commit=a, into="main",
                                                 merge=(False, "", "Head branch was modified. Review and try the merge again.")) is None)
                self.gone()
                self.assertNotIn("merge_failed", self.task, "a moved head is the developer's to accept again")
                self.assertEqual(self.scheduler(self.DONE, auto=None, at=b), (False, []), "b never merges on a's Accept")

    def test_a_read_while_working_of_another_head_ends_the_accept(self):
        """2. Once GitHub has shown the accepted a, the scheduler's read of b while the task is Working (its agent took up
        work again) ends the Accept too."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertFalse(self.accept(self.pending(a), commit=a, into="main", card=True), "checks still run")
        self.assertEqual(self.task["landing_accepted"].get("seen"), True, "GitHub showed a")
        self.task["state"] = "running"
        self.read(self.pending("b" * 40))
        self.gone()

    def test_an_expired_accept_takes_the_retry_a_red_base_set_aside_with_it(self):
        """3, review round 1: a red base set the Accept's queue retry aside (systemic's base_hold.dropped); the Accept
        ends when GitHub shows b, and the retry with it, so a green base later queues nothing on it."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertFalse(self.accept(self.pending(a), commit=a, into="main", card=True))
        self.task["base_hold"] = {"since": 1, "dropped": a}
        self.read(self.pending("b" * 40))
        self.gone()
        self.assertNotIn("dropped", self.task["base_hold"])

    def test_the_merge_guards_own_read_of_another_head_ends_the_accept(self):
        """2, any later read: a red base set the Accept's queue retry aside, and GitHub showed a; b is pushed outside
        Shepherdr before the scheduler read it. The base turns green and the retry's merge (systemic.let_go: the one
        merge call, reading GitHub itself) reads b: the Accept ends there too, before the checks' wait, so no retry of
        it is kept, GitHub is never asked to merge, and its card says what the Accept was for and what it is now."""
        from shepherdr_task import github, merge_guard, cutoff, issue_link, queue_owed, systemic, triage_fix
        for older in (False, True):
            with self.subTest(older=older):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                self.assertFalse(self.accept(self.pending(a), commit=a, into="main", card=True), "checks still run")
                self.assertEqual(self.task["landing_accepted"].get("seen"), True, "GitHub showed a")
                self.task["base_hold"] = {"since": 1, "dropped": a}
                self.task.pop("auto_merge", None)
                b, calls = "b" * 40, []
                gh = test_landing.github_as(lambda: self.view(b), calls)
                with mock.patch.object(github, "pr_view", lambda t: self.view(b)), \
                        mock.patch.object(github, "gh", gh), mock.patch.object(merge_guard.github, "gh", gh), \
                        mock.patch.object(systemic, "queue_entry", lambda t: None), \
                        mock.patch.object(merge_guard, "read", lambda s, t, v: v), \
                        mock.patch.object(cutoff, "read", lambda s, t, v, **k: v), \
                        mock.patch.object(issue_link, "merge_hold", lambda *x: None), \
                        mock.patch.object(queue_owed, "hold", lambda *x: None), \
                        mock.patch.object(triage_fix, "queue_hold", lambda *x: None), \
                        mock.patch("shepherdr_task.main_breaks.hold", lambda *x, **k: None):
                    systemic.let_go(self.store, "main", {"tasks": {}, "told": []}, [self.task], True, {})
                self.assertFalse(any(c[:2] == ("pr", "merge") for c in calls), "b never merges on a's Accept")
                self.gone()
                self.assertRegex(self.task.get("waits_why") or "", f"your Accept was for (commit )?{a[:7]}",
                              "its card says the Accept is over, and why")

    def test_a_clean_rebase_replays_on_a_git_before_2_40(self):
        """#923's must-keep 5 (layer 8): a git whose merge-tree has no --merge-base (2.38, 2.39) still replays a clean
        rebase, so `merge --rebased` lands the accepted commit rebased; an edit and its revert added after the Accept
        still asks again there."""
        from shepherdr_task import after_merge
        real = after_merge.git

        def old_git(cwd, *args, **k):   # git 2.38/2.39: merge-tree --write-tree, without --merge-base
            if args[:1] == ("merge-tree",) and any(str(a).startswith("--merge-base") for a in args):
                return False, "", "error: unknown option `merge-base=x'\nusage: git merge-tree [--write-tree] [<options>] <branch1> <branch2>"
            return real(cwd, *args, **k)
        for extra in (False, "revert"):
            with self.subTest(extra=extra), contextlib.ExitStack() as stack:
                self.setUp()
                self.local(stack)
                stack.enter_context(mock.patch.object(after_merge, "git", old_git))
                self.settings({"merge": "ask"})
                self.round(NONE)
                main = self.store.loc["folder"]
                if extra:
                    with self.assertRaises(Fail):
                        self.rebased_merge(extra=extra)
                    self.assertNotEqual(self.task["state"], "done", "asks again")
                    continue
                self.rebased_merge(extra=False)
                self.assertEqual(self.git(main, "rev-parse", "main"), self.git(self.wt, "rev-parse", "HEAD"), "landed")

    def test_an_expired_accepts_queued_merge_expires_with_it(self):
        """3. The Accept put it in GitHub's merge queue; b is pushed, GitHub drops it from the queue: the Accept ends and
        its queue entry with it, so no retry reaches the merge call without a fresh Accept."""
        from shepherdr_task import tick
        for older in (False, True):
            with self.subTest(older=older):
                self.setUp()
                self.settings({"merge": "ask"})
                self.round(NONE)
                a = self.handed_in("ask")
                self.task.pop("landing_v") if older else None
                self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True), "GitHub's merge: its queue")
                self.assertTrue(self.task.get("merge_queued"), "queued on the Accept")
                b = "b" * 40
                self.task["merge_queued"] = 1   # past the queue's grace
                calls = []
                with mock.patch.object(tick, "queue_entry", lambda t: {"in": False, "auto": False, "reason": "TIMED_OUT"}), \
                        mock.patch.object(tick, "queue_merge", lambda *x, **k: calls.append(x) or (True, None)):
                    self.read(self.view(b))
                self.gone()
                self.assertEqual(calls, [], "no retry of the queue's merge on an Accept that ended")


class AHoldBlocksMarkAsDone(_Gate):
    """A must-keep from other spaces' Assistants (Stable's code, 2026-12-03): a go-live change its Assistant held merged
    on a Mark as done. The developer's Mark as done passes its Assistant's hold only from a card that showed that hold
    at the commit it acts on (--on-hold, bound like #923's Accept); any other is refused with the hold's words, an agent
    never passes it, and an Accept given before the hold never lands a later merge (your Assistant's answer)."""
    GO_LIVE = "waits for the go-live on Monday"

    def on_hold(self):
        """Ready under Merge on its own once checks pass, its Assistant's hold (answer --land hold) at its commit."""
        self.settings({"merge": "checks"})
        self.round(NONE)
        a = self.handed_in("checks")
        self.task["on_hold"] = {"why": self.GO_LIVE, "head": a, "at": 1, "next": landing.ON_HOLD_NEXT}
        return a

    def not_accepted(self, **k):
        """The developer's Accept with k: refused with the hold's words, nothing merged, still On hold."""
        a = self.task["head"]
        with self.assertRaises(Fail) as e:
            self.assertFalse(self.accept(self.view(a), **k))
        self.assertIn(self.GO_LIVE, str(e.exception))
        self.assertIn("on_hold", self.task)
        self.assertNotEqual(self.task["state"], "done")
        self.assertNotIn("landing_accepted", self.task)

    def test_a_mark_as_done_from_a_view_that_didnt_show_the_hold_is_refused(self):
        a = self.on_hold()
        self.not_accepted(commit=a, into="main", card=True)   # an older tab, voice, a watch: the record, not the hold
        self.not_accepted()   # the developer's own shell, naming nothing

    def test_the_card_that_showed_the_hold_merges_it(self):
        a = self.on_hold()
        self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True, on_hold=a[:7],
                                    on_hold_at=self.task["on_hold"]["at"]))

    def test_an_old_cards_accept_never_passes_a_newer_hold_at_the_same_commit(self):
        """Review round 1 (blocker): the card showed the Monday hold; its Assistant replaced it with a Tuesday cutover hold
        at the same commit. That card's Merge anyway accepts nothing; the card showing the Tuesday hold merges it."""
        a = self.on_hold()
        monday = self.task["on_hold"]["at"]
        self.GO_LIVE = "waits for the Tuesday cutover"
        self.task["on_hold"] = {"why": self.GO_LIVE, "head": a, "at": monday + 1, "next": landing.ON_HOLD_NEXT}
        self.not_accepted(commit=a, into="main", card=True, on_hold=a[:7], on_hold_at=monday)
        self.not_accepted(commit=a, into="main", card=True, on_hold=a[:7])   # an older page: no hold named
        self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True, on_hold=a[:7], on_hold_at=monday + 1))

    def test_a_pull_request_already_in_githubs_queue_comes_out_when_its_assistant_holds_it(self):
        """Review round 1 (blocker): accepted and queued in GitHub's merge queue; its Assistant then holds it at the same
        commit. The scheduler takes it out of the queue, so GitHub never lands it on the earlier Accept."""
        from shepherdr_task import tick
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True), "GitHub's merge: its queue")
        self.task["on_hold"] = {"why": self.GO_LIVE, "head": a, "at": 2, "next": landing.ON_HOLD_NEXT}
        out = []
        with mock.patch.object(tick, "queue_entry", lambda t: {"in": True, "auto": False}), \
                mock.patch.object(tick, "unqueue", lambda q: out.append(q) or (True, "")):
            self.assertTrue(tick.refuse_queue(self.store, self.task, self.view(a), {}))
        self.assertEqual(len(out), 1, "taken out of GitHub's merge queue")
        self.assertIn(self.GO_LIVE, self.task["queue_refused"]["why"])

    def test_an_agent_never_passes_it(self):
        from shepherdr_task import vision_hold
        a = self.on_hold()
        with mock.patch.object(vision_hold, "by_person", lambda args=None: False):
            self.not_accepted(commit=a, into="main", card=True, on_hold=a)

    def test_an_accept_given_before_the_hold_never_lands_a_later_merge(self):
        """Accepted while its checks run (the scheduler's retry merges it later); its Assistant holds it meanwhile: the
        retry merges nothing, and the card that shows the hold is the one that can still merge it."""
        self.settings({"merge": "ask"})
        self.round(NONE)
        a = self.handed_in("ask")
        self.assertFalse(self.accept(self.pending(a), commit=a, into="main", card=True), "checks still run")
        self.task["on_hold"] = {"why": self.GO_LIVE, "head": a, "at": 2, "next": landing.ON_HOLD_NEXT}
        self.assertEqual(self.scheduler(self.DONE, auto=None), (False, []), "the go-live hold holds its retry")
        self.assertIn("on_hold", self.task)
        self.assertTrue(self.accept(self.view(a), commit=a, into="main", card=True, on_hold=a[:7],
                                    on_hold_at=self.task["on_hold"]["at"]))


class AFixForARedMain(unittest.TestCase):
    """dmalis/shepherdr#934: main red, and the task that fixes it waits for a green main only it can bring. The
    developer's own Accept of the head being merged passes the red-main hold whatever the Merge setting.
    test_main_breaks' GitHub fake and real base read (its Base's helpers as class attributes)."""
    import test_main_breaks as _m
    _b = _m.Base
    setUp_base, main_commit, merge, patch, git, commit, settings = _b.setUp, _b.main_commit, _b.merge, _b.patch, \
        _b.git, _b.commit, _b.settings
    setUp_flow = _b.setUp_flow
    check_run = staticmethod(_m.run)
    del _m, _b

    def setUp(self):
        import no_base_ci
        from shepherdr_task import main_breaks
        self.setUp_base()
        self.patch(main_breaks, "look", no_base_ci._real_look)   # this file's module setup reads no base: this one does

    def test_the_developers_accept_passes_the_red_main_hold_whatever_merge_says(self):
        """Their Accept of the head (landing_accepted), merged later by Shepherdr's own retry (no accept flag, merge_by
        not theirs: Merge on its own's), passes; with no Accept, or one of another commit, it waits."""
        for merge in ("checks", "auto", "ask", None):
            for by in ("shepherdr", None, "agent"):
                with self.subTest(merge=merge, by=by):
                    self.setUp()
                    self.settings({"merge": merge} if merge else {})
                    self.main_commit("broken", self.check_run("check", "FAILURE", 7))
                    self.task.pop("merge_by", None)
                    self.task.update({"merge_by": by} if by else {})
                    ok, err, held = self.merge()
                    self.assertTrue(held and err.startswith("Waits: main is red since "), err)
                    self.task["landing_accepted"] = {"head": self.task["head"], "base": "main"}
                    ok, err, held = self.merge()
                    self.assertTrue(ok and not held, err)
                    self.assertEqual(self.task["red_merge"]["by"], "person", "its card: merged on your Accept")


    def test_a_task_only_its_red_main_holds_names_the_persons_accept_on_its_record(self):
        """#934 part 1, the engine's side: the wait's record (base_wait) names the person's Accept, the commit it lands
        and its words, once its own checks pass; the card and Needs you render it (their own task). Still running: no
        Accept offered. Their Accept of that commit then lands it."""
        from shepherdr_task import main_breaks, merge_guard
        self.main_commit("broken", self.check_run("check", "FAILURE", 7))
        t, head = self.task, self.task["head"]
        running = {"headRefOid": head, "baseRefName": "main", "state": "OPEN",
                   "statusCheckRollup": [{"name": "Check", "status": "IN_PROGRESS", "conclusion": ""}]}
        self.gh.into = "main"
        ok, err, held = merge_guard.pr_merge(t, head, "--squash", running, self.store, call=self.gh)
        self.assertTrue(held)
        self.assertNotIn("accept", t.get("base_wait") or {}, "its own checks still run: nothing to accept yet")
        ok, err, held = self.merge()
        self.assertTrue(held and main_breaks.waits(err), err)
        self.assertEqual(t["base_wait"]["accept"], {"head": head, "words": main_breaks.accept_words("main")})
        self.assertEqual(t["base_wait"]["accept"]["words"], "Merges while main is red, on your Accept: its own checks pass")
        t["landing_accepted"] = {"head": t["base_wait"]["accept"]["head"], "base": "main"}
        ok, err, held = self.merge()
        self.assertTrue(ok and not held, err)
        self.assertNotIn("base_wait", t)

class AMissingRunIsMissing(unittest.TestCase):
    """dmalis/shepherdr#913: main's newest commit got no run of its required check while another one ran: the wait
    said "still being checked" for half an hour. A check with no run at all is missing, never pending; a run that
    exists is running, with its link."""
    _f = AFixForARedMain
    setUp, setUp_base, setUp_flow, main_commit, merge, patch, git, commit, settings, check_run = _f.setUp, _f.setUp_base, \
        _f.setUp_flow, _f.main_commit, _f.merge, _f.patch, _f.git, _f.commit, _f.settings, staticmethod(_f.check_run)
    del _f

    def test_a_required_check_with_no_run_is_missing_while_another_runs(self):
        self.main_commit("merged", self.check_run("preview", None, 8, status="IN_PROGRESS", wf="preview.yml"))
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit has no checks on GitHub yet"))
        self.assertEqual(self.task["base_wait"]["state"], "missing")

    def test_a_run_that_exists_is_running_with_its_link(self):
        from test_main_breaks import RUN
        self.main_commit("merged", self.check_run("check", None, 9, status="QUEUED"))
        ok, err, held = self.merge()
        self.assertEqual((held, err), (True, "Waits: main's newest commit is still being checked"))
        bw = self.task["base_wait"]
        self.assertEqual((bw["state"], bw.get("check"), bw.get("url")), ("running", "check", RUN.format(9)))


class OneListOfHolds(unittest.TestCase):
    """merge_gate.decide: may this merge now? The holds are one ordered list (merge_gate.HOLDS), in today's order of the
    one merge guard; a new hold is one entry. The first that holds answers, a wait as its owner's, a failure as its
    worker's; the holds before the read ask GitHub nothing."""

    def setUp(self):
        from shepherdr_task import merge_gate
        self.gate = merge_gate
        self.said = {}   # reason -> the words its hold gives now
        self.reads = []
        for entry in merge_gate.HOLDS:
            if entry != merge_gate.READ:
                p = mock.patch.object(merge_gate, entry[3].__name__,
                                      lambda s, t, head, v, accept, call, forge, _r=entry[0]: self.said.get(_r))
                p.start()
                self.addCleanup(p.stop)
        p = mock.patch.object(merge_gate, "_view", lambda s, t: self.reads.append(1) or {"headRefOid": "a"})
        p.start()
        self.addCleanup(p.stop)
        # the table rebuilt on the patched functions, in the same order
        table = tuple(e if e == merge_gate.READ else (*e[:3], getattr(merge_gate, e[3].__name__)) for e in merge_gate.HOLDS)
        p = mock.patch.object(merge_gate, "HOLDS", table)
        p.start()
        self.addCleanup(p.stop)

    def test_the_order_is_the_one_merge_guards(self):
        names = [e if e == self.gate.READ else e[0] for e in self.gate.HOLDS]
        self.assertEqual(names, ["triage", "landing", "vision", "read", "checks", "main-red", "issue", "queue-owed", "up-to-date",
                                 "pre-ready"])

    def test_nothing_holds_it_goes_on_the_view_it_read(self):
        self.assertEqual(self.gate.decide(None, {}, "a"), (None, {"headRefOid": "a"}))
        self.assertEqual(self.reads, [1], "read once")

    def test_the_first_that_holds_answers_and_its_owner_is_said(self):
        from shepherdr_task import landing, main_breaks
        self.said.update({"main-red": "Waits: main is red since 14:05 (check)", "issue": "Name its issue."})
        held, _ = self.gate.decide(None, {}, "a", {"headRefOid": "a"})
        self.assertEqual((held.reason, held.owner, held.words), ("main-red", "github", self.said["main-red"]))
        self.assertTrue(main_breaks.waits(held.words))
        self.said["landing"] = landing.HELD
        held, _ = self.gate.decide(None, {}, "a", {"headRefOid": "a"})
        self.assertEqual((held.reason, held.owner), ("landing", "person"))
        self.said = {"checks": "Checks failing: lint"}
        held, _ = self.gate.decide(None, {}, "a", {"headRefOid": "a"})
        self.assertEqual((held.reason, held.owner), ("checks", "worker"), "a failure goes back to its worker")

    def test_a_hold_before_the_read_asks_github_nothing(self):
        from shepherdr_task import triage_fix
        self.said["triage"] = triage_fix.PAUSED
        held, v = self.gate.decide(None, {}, "a")
        self.assertEqual((held.reason, v, self.reads), ("triage", None, []))


if __name__ == "__main__":
    unittest.main()
