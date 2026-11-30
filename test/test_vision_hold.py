"""Who may change the vision file (dmalis/shepherdr#616): a setting the tool enforces, Changes to the vision file.

"Wait for my Accept" (the default): a pull request whose change adds, changes, renames or removes the task's vision file
never merges on its own, whatever Merge says; Accept merges it. "Like any other change": it follows Merge. Bound to the
exact head. Run in test_herdr_task.TaskFlow's throwaway git repo and store (its setUp reused, never subclassed); gh is
always a fake."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from herdr_task import merge_guard, vision, vision_hold  # noqa: E402
from herdr_task.base import Fail  # noqa: E402
import herdr_task.commands as commands  # noqa: E402
import test_herdr_task  # noqa: E402  (its class reused below, never imported by name: it would run here too)

PLAIN = "# Vision\n\nShips small, readable changes.\n"


class Base(unittest.TestCase):
    _f = test_herdr_task.TaskFlow
    setUp_flow, patch, git, commit, settings = _f.setUp, _f.patch, _f.git, _f.commit, _f.settings

    def setUp(self):
        self.setUp_flow()
        self.wt = self.task["worktree"]
        # the project has a vision file on main, and the task started with it
        with open(os.path.join(self.main, "VISION.md"), "w") as f:
            f.write(PLAIN)
        self.git(self.main, "add", "VISION.md")
        self.git(self.main, "commit", "-q", "-m", "vision")
        self.git(self.wt, "merge", "-q", "--ff-only", "main")
        self.task["vision"] = {"state": "used", "path": "VISION.md", "at": 1}
        self.task["pr"] = {"number": 7, "repo": "o/r", "url": "u7"}
        # its pull request's base on GitHub, as ready and the merge guard read it (pr_base: its own test below)
        self.pr_base = self.github_base("main")
        self.patch(vision_hold, "pr_base", lambda t, call=None: self.pr_base)
        self.use({})

    def github_base(self, ref, name="main"):
        return {"name": name, "oid": self.git(self.main, "rev-parse", ref)}

    def use(self, d):
        self.settings_mod = self.settings(d)
        self.patch(os, "environ", {**os.environ, "HERDR_TASK_SETTINGS": self.settings_mod.SETTINGS})

    def change(self, words="A new line.\n", rel="VISION.md"):
        with open(os.path.join(self.wt, rel), "a") as f:
            f.write(words)
        self.git(self.wt, "add", rel)
        self.git(self.wt, "commit", "-q", "-m", "change the vision")
        return self.head()

    def head(self):
        self.task["head"] = self.git(self.wt, "rev-parse", "HEAD")
        return self.task["head"]

    def policy(self, merge="auto"):
        self.head()
        return vision_hold.policy(self.store, self.task, merge)


class TheSetting(Base):
    def test_default_everywhere_repo_and_task_with_their_sources(self):
        s, t = self.store, self.task
        self.assertEqual(self.settings_mod.DEFAULTS["tasks"]["vision_changes"], vision_hold.DEFAULT)
        self.assertEqual(vision_hold.mode(s, t), ("accept", None))
        self.use({"everywhere": {"tasks": {"vision_changes": "merge"}}})
        self.assertEqual(vision_hold.mode(s, t), ("merge", "all"))
        self.use({"repos": {self.main: {"tasks": {"vision_changes": "merge"}}}})
        self.assertEqual(vision_hold.mode(s, t), ("merge", "repo"))
        # review round 1: a value set by hand that equals the default keeps its source
        self.use({"everywhere": {"tasks": {"vision_changes": "accept"}}})
        self.assertEqual(vision_hold.mode(s, t), ("accept", "all"))
        self.use({"repos": {self.main: {"tasks": {"vision_changes": "merge"}}}})
        self.settings_mod.set_task(t, "vision_changes", "wait for my accept")
        self.assertEqual(vision_hold.mode(s, t), ("accept", "task"))
        self.settings_mod.set_task(t, "vision_changes", "")
        self.assertEqual(vision_hold.mode(s, t), ("merge", "repo"))
        with self.assertRaises(Fail):
            self.settings_mod.set_task(t, "vision_changes", "sometimes")
        # a value the file can't mean is the default
        self.use({"everywhere": {"tasks": {"vision_changes": "nonsense"}}})
        self.assertEqual(vision_hold.mode(s, t)[0], "accept")

    def test_show_says_it_beside_the_vision_line_with_its_source(self):
        block = self.settings_mod.settings_block(self.store, self.task, sources=True)
        self.assertIn("- Vision changes: wait for the person's Accept: a pull request that changes VISION.md never merges "
                      "on its own, whatever Merge says (Herdr's default)", block)
        self.settings_mod.set_task(self.task, "vision_changes", "merge")
        block = self.settings_mod.settings_block(self.store, self.task, sources=True)
        # review round 1: nothing records who set a task's own, so show never says the assistant did
        self.assertIn("- Vision changes: like any other change: a change to VISION.md merges as Merge says (set for this "
                      "task; who set it isn't recorded)", block)
        self.assertEqual(self.settings_mod.SET_BY["task"], "set by the assistant for this task",
                         "upstream's words for its own task overrides stay as they are")
        # nothing watched: no line
        self.use({"everywhere": {"plugins_off": ["vision"]}})
        self.assertNotIn("Vision changes", self.settings_mod.settings_block(self.store, self.task, sources=True))


class TheHold(Base):
    def test_a_change_to_the_vision_file_waits_for_accept_whatever_merge_says(self):
        self.change()
        for merge in ("auto", "checks"):
            self.assertEqual(self.policy(merge), "ask")
            self.assertEqual(self.task["vision_held"], {"head": self.task["head"], "why": vision_hold.WHY + "."})
        self.assertEqual(vision_hold.card_words(self.task), "Waits for your Accept: it changes the project's vision file.")

    def test_like_any_other_change_follows_merge(self):
        self.use({"everywhere": {"tasks": {"vision_changes": "merge"}}})
        self.change()
        self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("vision_held", self.task)
        self.assertIsNone(vision_hold.merge_hold(self.store, self.task, self.task["head"]))

    def test_a_change_that_leaves_it_alone_merges_as_before(self):
        self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("vision_held", self.task)
        self.assertIsNone(vision_hold.merge_hold(self.store, self.task, self.task["head"]))

    def test_a_rename_or_a_delete_counts_as_a_change(self):
        self.git(self.wt, "mv", "VISION.md", "OLD-VISION.md")
        self.git(self.wt, "commit", "-q", "-m", "rename")
        self.assertEqual(self.policy("auto"), "ask")
        self.git(self.wt, "reset", "-q", "--hard", "main")
        self.git(self.wt, "rm", "-q", "VISION.md")
        self.git(self.wt, "commit", "-q", "-m", "delete")
        self.assertEqual(self.policy("auto"), "ask")

    def test_a_vision_file_set_elsewhere_or_added_counts_too(self):
        self.task["vision"] = {"state": "missing", "path": "docs/vision.md", "at": 1}
        os.makedirs(os.path.join(self.wt, "docs"))
        self.commit(self.wt, "a vision for the first time", "docs/vision.md")
        self.assertEqual(self.policy("auto"), "ask", "adding the task's vision file is a change to it")
        self.change()   # the project's VISION.md is not this task's vision file
        self.task["vision"]["path"] = "other.md"
        self.assertEqual(self.policy("auto"), "auto")

    def test_merge_ask_me_first_is_as_before(self):
        self.change()
        self.assertEqual(self.policy("ask"), "ask")
        self.assertNotIn("vision_held", self.task, "the card keeps Merge's own words")

    def test_the_plugin_off_or_the_vision_off_holds_nothing(self):
        self.change()
        self.use({"everywhere": {"plugins_off": ["vision"]}})
        self.assertEqual(self.policy("auto"), "auto")
        self.assertIsNone(vision_hold.merge_hold(self.store, self.task, self.task["head"]))
        self.use({})
        self.task["vision"] = {"state": "off", "path": "VISION.md", "at": 1}
        self.assertEqual(self.policy("auto"), "auto")
        # started before the plugin: its project's file now, off there
        self.task.pop("vision")
        self.use({"repos": {self.main: {"tasks": {"vision": False}}}})
        self.assertEqual(self.policy("auto"), "auto")
        self.use({})
        self.assertEqual(self.policy("auto"), "ask")

    def test_the_vision_turned_off_after_the_task_started_holds_nothing(self):
        """review round 1: a task that kept its file at start, then its project's vision switched off"""
        self.change()
        self.use({"repos": {self.main: {"tasks": {"vision": False}}}})
        self.assertEqual(self.policy("auto"), "auto")
        self.assertIsNone(vision_hold.merge_hold(self.store, self.task, self.task["head"]))
        self.assertIsNone(vision_hold.line(self.store, self.task))

    def test_a_merge_here_without_a_pull_request_follows_merge(self):
        """review round 1: the setting is about pull requests; a local merge (no pull request) is as before"""
        self.task.pop("pr")
        self.change()
        self.assertEqual(self.policy("auto"), "auto")
        self.assertNotIn("vision_held", self.task)

    def test_a_commit_it_can_t_read_holds(self):
        self.change()
        self.task["head"] = "f" * 40
        self.assertEqual(vision_hold.policy(self.store, self.task, "auto"), "ask")
        self.assertIn("couldn't read whether", self.task["vision_held"]["why"])


class AtTheMerge(Base):
    """The one merge guard judges the very commit it merges; the person's Accept merges what they accepted."""

    def pr_merge(self, head, accept=False):
        calls = []

        def gh(*a):
            calls.append(a)
            return True, "", ""
        v = {"headRefOid": head, "statusCheckRollup": []}
        ok, err, held = merge_guard.pr_merge(self.task, head, "--squash", v, self.store, call=gh, accept=accept)
        return held, err, [c for c in calls if c[:2] == ("pr", "merge")]

    def test_held_until_accept_and_the_accepted_head_merges_later_on_its_own(self):
        a = self.change()
        self.policy("auto")
        self.task["auto_merge"] = "checks"
        held, err, merged = self.pr_merge(a)
        self.assertTrue(held)
        self.assertEqual(err, vision_hold.HELD)
        self.assertEqual(merged, [], "GitHub is never asked")
        self.assertNotIn("auto_merge", self.task, "parked for the person")
        self.assertTrue(commands.merge_waits(err), "a wait, never its agent's merge failure")
        # Accept while its checks run (commands._merge_now, before anything waits): the accepted head merges once they
        # pass, on the tick's own merge
        vision_hold.accepted(self.task)
        self.assertNotIn("vision_held", self.task)
        held, err, merged = self.pr_merge(a)
        self.assertFalse(held, err)
        self.assertEqual(len(merged), 1)
        # a later head that still changes it waits for a new Accept
        b = self.change("Another line.\n")
        held, err, merged = self.pr_merge(b)
        self.assertTrue(held)
        self.assertEqual(merged, [])
        self.assertEqual(self.task["waits_why"], vision_hold.WHY + ".")
        # the card's Accept merges it
        held, err, merged = self.pr_merge(b, accept=True)
        self.assertFalse(held, err)
        self.assertEqual(len(merged), 1)
        self.assertEqual(self.task["vision_accepted"], [b])

    def test_a_push_after_ready_that_adds_a_vision_change_is_held(self):
        a = self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.policy("auto"), "auto")
        held, _, merged = self.pr_merge(a)
        self.assertFalse(held)
        b = self.change()
        held, err, merged = self.pr_merge(b)
        self.assertTrue(held)
        self.assertEqual(merged, [])
        self.assertEqual(self.task["vision_held"]["head"], b)

    def test_a_retargeted_pull_request_is_judged_against_its_base_on_github(self):
        """review round 1 (blocker): retargeted from main to release, its change there includes VISION.md. Round 2:
        GitHub's release, the very commit, never a local branch of that name (here, one that has the file)."""
        self.git(self.main, "branch", "release", "main")      # the local release: has VISION.md
        a = self.commit(self.wt, "other work", "a.txt")
        self.head()
        self.assertFalse(self.pr_merge(a)[0], "against main it leaves the file alone")
        self.task.pop("vision_held", None)
        self.pr_base = self.github_base("main~1", "release")   # GitHub's release: before the vision file came
        held, err, merged = self.pr_merge(a)
        self.assertTrue(held)
        self.assertEqual(err, vision_hold.HELD)
        self.assertEqual(merged, [])

    def test_ready_goes_by_github_s_base_never_a_stale_one_here(self):
        """review round 2: GitHub's base already has the vision change this branch carries; main here doesn't"""
        self.git(self.wt, "checkout", "-q", "-b", "upstream-vision")
        x = self.change()
        self.git(self.wt, "checkout", "-q", "-")
        self.git(self.wt, "merge", "-q", "--ff-only", x)
        self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.policy("auto"), "ask", "against main here it changes the file")
        self.pr_base = {"name": "main", "oid": x}
        self.assertEqual(self.policy("auto"), "auto", "GitHub's diff has only a.txt")
        self.assertNotIn("vision_held", self.task)

    def test_a_base_github_names_that_isn_t_here_holds_as_unread(self):
        a = self.change()
        self.pr_base = {"name": None, "oid": "e" * 40}
        held, err, merged = self.pr_merge(a)
        self.assertTrue(held)
        self.assertIn("couldn't read whether", self.task["vision_held"]["why"])
        self.assertEqual(merged, [])

    def test_github_not_saying_its_base_tries_again_later_and_parks_nothing(self):
        a = self.change()
        self.task["auto_merge"] = "checks"
        self.pr_base = None
        held, err, merged = self.pr_merge(a)
        self.assertTrue(held)
        self.assertTrue(merge_guard.checks_wait(err), err)
        self.assertEqual(merged, [])
        self.assertEqual(self.task["auto_merge"], "checks")
        self.assertNotIn("vision_held", self.task)

    def test_its_base_is_read_from_github_by_the_merge_s_own_gh(self):
        calls = []

        def gh(*a):
            calls.append(a)
            return True, '{"baseRefName": "release", "baseRefOid": "' + "a" * 40 + '"}', ""
        self.assertEqual(self._pr_base(self.task, gh), {"name": "release", "oid": "a" * 40})
        self.assertEqual(calls, [("pr", "view", "7", "--repo", "o/r", "--json", "baseRefName,baseRefOid")])
        self.assertIsNone(self._pr_base(self.task, lambda *a: (False, "", "boom")))
        self.assertIsNone(self._pr_base(self.task, lambda *a: (True, "not json", "")))
        self.assertIsNone(self._pr_base(self.task, lambda *a: (True, '{"baseRefName": "main"}', "")), "no commit: unsaid")
        odd = self._pr_base(self.task, lambda *a: (True, '{"baseRefName": "--upload-pack=x", "baseRefOid": "' + "a" * 40 + '"}', ""))
        self.assertEqual(odd, {"name": None, "oid": "a" * 40}, "a name never fetched by when it reads as an option")

    _pr_base = staticmethod(vision_hold.pr_base)

    def test_a_push_github_shows_after_ready_parks_for_the_person_never_its_worker(self):
        """review round 1: the head GitHub shows isn't the one pushed (commands._merge_now's catch-up path)"""
        from unittest import mock
        a = self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.policy("auto"), "auto")
        b = self.change()
        self.task.update(pushed={"sha": a, "at": 0}, auto_merge="auto")
        v = {"state": "OPEN", "headRefOid": b}
        with mock.patch.object(commands, "pr_view", lambda t: v), mock.patch.object(commands, "note_checks", lambda *x: None), \
                mock.patch.object(commands.merge_guard, "read", lambda s, t, v: v), \
                mock.patch.object(commands.merge_guard, "note", lambda t, v: None), \
                mock.patch.object(commands.ghbudget, "held", lambda *x: None):
            err = commands._merge_now(self.store, self.task)
        self.assertEqual(err, vision_hold.HELD)
        self.assertTrue(commands.merge_waits(err), "a wait: the tick never sends it to its worker")
        self.assertEqual(self.task["vision_held"]["head"], b)
        self.assertNotIn("auto_merge", self.task)
        self.assertNotIn("attention", self.task)
        # review round 2: the card's Accept covers the commit it showed held, so once ready pushes it, it merges
        # without being asked again (the push itself stays upstream's pin)
        vision_hold.accepted(self.task)
        self.assertIn(b, vision_hold.accepted_heads(self.task))
        self.task["head"] = b
        self.assertIsNone(vision_hold.merge_hold(self.store, self.task, b))
        # GitHub not saying its base on that path: tried again, never its worker
        self.task.pop("vision_accepted")
        self.pr_base = None
        with mock.patch.object(commands, "pr_view", lambda t: v), mock.patch.object(commands, "note_checks", lambda *x: None), \
                mock.patch.object(commands.merge_guard, "read", lambda s, t, v: v), \
                mock.patch.object(commands.merge_guard, "note", lambda t, v: None), \
                mock.patch.object(commands.ghbudget, "held", lambda *x: None):
            err = commands._merge_now(self.store, self.task)
        self.assertTrue(err.startswith("Couldn't reach"), err)
        self.assertTrue(commands.merge_waits(err))
        self.assertNotIn("attention", self.task)

    def test_herdr_s_own_restack_of_the_accepted_commit_merges(self):
        a = self.change()
        vision_hold.accepted(self.task, a)
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "main moves")
        self.git(self.wt, "rebase", "-q", "main")
        b = self.head()
        self.task["moved_heads"] = [{"from": a, "to": b}]
        held, err, _ = self.pr_merge(b)
        self.assertFalse(held, err)


class Ready(Base):
    """The real ready (commands.finalize) with a fake pull request: the card says why, and nothing merges."""

    def ready(self, merge="auto"):
        merged = []
        self.patch(commands, "github", lambda s: "o/r")
        self.patch(commands, "pr_open", lambda s, t, repo, summary=None: t.setdefault("pr", {"number": 7, "url": "u7", "repo": "o/r"}))
        self.patch(commands, "merge_policy", lambda s, t: merge)
        self.patch(commands, "merge_now", lambda s, t, accept=False: merged.append(accept))
        self.task["proof"] = "a1"   # Proof is on by default: its own hold (proof_hold.py) stays out of the way
        self.task.pop("pr")   # ready opens it (pr_open above)
        self.head()
        return commands.finalize(self.store, self.task), merged

    def test_ready_holds_a_vision_change_and_says_why(self):
        self.change()
        msg, merged = self.ready("auto")
        self.assertEqual(merged, [])
        self.assertIn("Waits for your Accept: it changes the project's vision file.", msg)
        self.assertIn("the person reads it and merges it from its card", msg)
        self.assertEqual(self.task["waits_why"], vision_hold.WHY + ".")
        self.assertNotIn("auto_merge", self.task)

    def test_ready_merges_a_change_that_leaves_it_alone(self):
        self.commit(self.wt, "other work", "a.txt")
        msg, merged = self.ready("auto")
        self.assertEqual(merged, [False])
        self.assertNotIn("vision_held", self.task)

    def test_an_earlier_accept_never_merges_a_new_vision_change(self):
        self.commit(self.wt, "other work", "a.txt")
        vision_hold.accepted(self.task, self.head())
        self.task["merge_asked"] = 1
        self.change()
        msg, merged = self.ready("ask")
        self.assertNotEqual(self.task.get("auto_merge"), "checks")
        self.assertIn("Waits for your Accept", msg)


class Guidance(unittest.TestCase):
    def test_the_assistant_hears_the_setting_not_a_rule_of_its_own(self):
        self.assertIn("Changes to the vision file", vision.HOW)
        self.assertNotIn("never change the file without the person's yes", vision.HOW)

    def test_the_seams_it_hangs_on(self):
        """dmalis/shepherdr#616 pins: the one merge guard calls it, ready's policy and Accept do too."""
        import inspect
        self.assertIn("vision_hold", inspect.getsource(merge_guard.pr_merge))
        self.assertIn("vision_hold.policy", inspect.getsource(commands.finalize))
        self.assertIn("vision_hold.accepted", inspect.getsource(commands._merge_now))
        self.assertTrue(commands.merge_waits(vision_hold.HELD))


if __name__ == "__main__":
    unittest.main()
