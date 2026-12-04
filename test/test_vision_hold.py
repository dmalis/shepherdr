"""Who may change the vision file (dmalis/shepherdr#616): a setting the tool enforces, Changes to the vision file.

"Wait for my Accept" (the default): a pull request whose change adds, changes, renames or removes the task's vision file
never merges on its own, whatever Merge says; Accept merges it. "Like any other change": it follows Merge. Bound to the
exact head. Run in test_task_delivery.TaskFlow's throwaway git repo and store (its setUp reused, never subclassed); gh is
always a fake."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from shepherdr_task import merge_guard, vision, vision_hold  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from cmdspace import commands  # noqa: E402
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
import test_task_delivery  # noqa: E402

PLAIN = "# Vision\n\nShips small, readable changes.\n"


class Base(unittest.TestCase):
    _f = test_task_delivery.TaskFlow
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
        self.task["proof"] = "its-proof"   # SD-576: Proof (on by default) with none yet holds a merge on its own too
        self.task["pr"] = {"number": 7, "repo": "o/r", "url": "u7"}
        # its pull request's base on GitHub, as ready and the merge guard read it (pr_base: its own test below)
        self.pr_base = self.github_base("main")
        self.patch(vision_hold, "pr_base", lambda t, call=None: self.pr_base)
        self.use({})

    def github_base(self, ref, name="main"):
        return {"name": name, "oid": self.git(self.main, "rev-parse", ref)}

    def at(self, head, why=None):
        """The pair a hold or an Accept is for: head and the base commit GitHub shows now (and the card's why)."""
        return {"head": head, "base": self.pr_base["oid"], **({"why": why} if why else {})}

    def use(self, d, holds=True):
        """d as the settings file. holds: Everywhere's Changes to the vision file set to Wait for my Accept, unless d
        sets it itself (#603: Shepherdr's default is Like any other change, which holds nothing)."""
        if holds and "vision_changes" not in json.dumps(d):
            every = d.get("everywhere") or {}
            d = {**d, "everywhere": {**every, "tasks": {**(every.get("tasks") or {}), "vision_changes": "accept"}}}
        self.settings_mod = self.settings(d)
        # the person's own shell (no herdr-core terminal): the agent cases below say theirs
        env = {k: v for k, v in os.environ.items() if k not in ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET")}
        self.patch(os, "environ", {**env, "SHEPHERDR_TASK_SETTINGS": self.settings_mod.SETTINGS})

    def change(self, words="A new line.\n", rel="VISION.md"):
        with open(os.path.join(self.wt, rel), "a") as f:
            f.write(words)
        self.git(self.wt, "add", rel)
        self.git(self.wt, "commit", "-q", "-m", "change the vision")
        return self.head()

    def accept_card(self):
        """The card's Accept: the pair it shows (vision_held) sent with it (offer), then commands._merge_now's asked()."""
        h = self.task.get("vision_held") or {}
        vision_hold.offer(self.task, h.get("head"), h.get("base"))
        vision_hold.asked(self.store, self.task)

    def head(self):
        self.task["head"] = self.git(self.wt, "rev-parse", "HEAD")
        return self.task["head"]

    def policy(self, merge="auto"):
        self.head()
        return vision_hold.policy(self.store, self.task, merge)


class TheSetting(Base):
    def test_default_everywhere_repo_and_task_with_their_sources(self):
        s, t = self.store, self.task
        self.use({}, holds=False)
        self.assertEqual(self.settings_mod.DEFAULTS["tasks"]["vision_changes"], vision_hold.DEFAULT)
        self.assertEqual(vision_hold.mode(s, t), ("merge", None))   # #603: Like any other change is the default
        self.use({"everywhere": {"tasks": {"vision_changes": "accept"}}})
        self.assertEqual(vision_hold.mode(s, t), ("accept", "all"))
        self.use({"repos": {self.main: {"tasks": {"vision_changes": "accept"}}}})
        self.assertEqual(vision_hold.mode(s, t), ("accept", "repo"))
        # review round 1: a value set by hand that equals the default keeps its source
        self.use({"everywhere": {"tasks": {"vision_changes": "merge"}}})
        self.assertEqual(vision_hold.mode(s, t), ("merge", "all"))
        self.use({"repos": {self.main: {"tasks": {"vision_changes": "merge"}}}})
        self.settings_mod.set_task(t, "vision_changes", "wait for my accept")
        self.assertEqual(vision_hold.mode(s, t), ("accept", "task"))
        self.settings_mod.set_task(t, "vision_changes", "")
        self.assertEqual(vision_hold.mode(s, t), ("merge", "repo"))
        with self.assertRaises(Fail):
            self.settings_mod.set_task(t, "vision_changes", "sometimes")
        # a value the file can't mean is the default
        self.use({"everywhere": {"tasks": {"vision_changes": "nonsense"}}})
        self.assertEqual(vision_hold.mode(s, t)[0], "merge")

    def test_show_says_it_beside_the_vision_line_with_its_source(self):
        self.use({}, holds=False)
        block = self.settings_mod.settings_block(self.store, self.task, sources=True)
        # #603: Like any other change is the default
        self.assertIn("- Vision changes: like any other change: a change to VISION.md merges as Merge says (Herdr's "
                      "default)", block)
        self.settings_mod.set_task(self.task, "vision_changes", "accept")
        block = self.settings_mod.settings_block(self.store, self.task, sources=True)
        # review round 1: nothing records who set a task's own, so show never says the assistant did
        self.assertIn("- Vision changes: wait for the person's Accept: a pull request that changes VISION.md never merges "
                      "on its own, whatever Merge says (set for this task; who set it isn't recorded)", block)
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
            self.assertEqual(self.task["vision_held"], self.at(self.task["head"], vision_hold.WHY + "."), "the card shows the pair")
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
        self.git(self.wt, "rm", "-q", "-f", "VISION.md")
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
        # started with no path resolved (the plugin off then, or before it): nothing watched, it follows Merge
        self.task.pop("vision")
        self.use({"repos": {self.main: {"tasks": {"vision": False}}}})
        self.assertEqual(self.policy("auto"), "auto")

    def test_a_task_with_no_saved_snapshot_still_waits_for_accept(self):
        """Layer 17 (the gates hold on every path): a task started with no vision kept (the plugin off then, or before
        it) watches the file its project's settings name now, judged on the pull request's own diff."""
        self.task.pop("vision")
        self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.policy("auto"), "auto", "a diff that leaves VISION.md alone merges as Merge says")
        self.change()
        self.assertEqual(self.policy("auto"), "ask")
        self.assertEqual(vision_hold.watched(self.store, self.task), "VISION.md")
        self.use({"everywhere": {"tasks": {"vision_changes": "merge"}}})
        self.task.pop("vision_held", None)
        self.assertEqual(self.policy("auto"), "auto", "Like any other change: Merge says")

    def test_a_tasks_own_vision_never_takes_the_hold_off_its_projects_file(self):
        """Layer 17 review (the gates hold on every path): a task's own --set vision, off or another path, now or kept
        from its start, never moves the hold off the file its project's settings name."""
        self.change()
        for own, kept in ((False, "used"), (False, "off"), ("docs/other.md", "missing")):
            with self.subTest(own=own, kept=kept):
                self.task.pop("vision_held", None)
                self.task["set"] = {"vision": own}
                self.task["vision"] = {"state": kept, "path": own or "VISION.md", "at": 1}
                self.assertEqual(self.policy("auto"), "ask")
                self.assertEqual(vision_hold.watched(self.store, self.task), "VISION.md")
        self.task.pop("set")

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
        # Accept while its checks run (commands._merge_now, before anything waits): it is for the pair its card showed,
        # which merges once they pass, on the tick's own merge
        self.accept_card()
        self.assertEqual(self.task["vision_for"], self.at(a))
        held, err, merged = self.pr_merge(a)
        self.assertFalse(held, err)
        self.assertEqual(len(merged), 1)
        self.assertNotIn("vision_held", self.task)
        # a later head that still changes it waits for a new Accept, the card showing the new pair
        b = self.change("Another line.\n")
        held, err, merged = self.pr_merge(b)
        self.assertTrue(held)
        self.assertEqual(merged, [])
        self.assertEqual(self.task["waits_why"], vision_hold.WHY + ".")
        self.assertEqual(self.task["vision_held"], self.at(b, vision_hold.WHY + "."))
        self.assertNotIn("vision_for", self.task, "the Accept for a's pair is never spent on b")
        # the card's Accept merges it
        self.accept_card()
        held, err, merged = self.pr_merge(b, accept=True)
        self.assertFalse(held, err)
        self.assertEqual(len(merged), 1)

    def test_github_s_base_moving_after_the_accept_merges_nothing(self):
        """Codex's check: the Accept is for the head and the base its card showed; GitHub at another base, nothing
        merges, the Accept isn't spent on it, and the card shows the new pair"""
        a = self.change()
        self.policy("auto")
        self.accept_card()
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "main moves")
        self.pr_base = self.github_base("main")
        held, err, merged = self.pr_merge(a, accept=True)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"], self.at(a, vision_hold.WHY + "."), "judged again, at the new pair")
        self.assertNotIn("vision_for", self.task)
        # its base moved to one where its change leaves the file alone: still nothing merges on the Accept for the
        # other pair; the card says it moved
        self.accept_card()
        self.git(self.main, "checkout", "-q", "-b", "has-it")
        self.git(self.main, "merge", "-q", "--no-ff", "-m", "the change already there", a)
        self.pr_base = self.github_base("has-it", "has-it")
        held, err, merged = self.pr_merge(a, accept=True)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"], self.at(a, vision_hold.MOVED + "."))
        # the Accept of that pair merges it, with --match-head-commit as before
        self.accept_card()
        held, err, merged = self.pr_merge(a, accept=True)
        self.assertFalse(held, err)
        self.assertEqual(merged[0][merged[0].index("--match-head-commit") + 1], a)

    def test_the_accept_is_for_the_pair_the_card_sent(self):
        """Codex's check: the card shows the pair and its click sends it; a card that showed another pair than the
        one held now merges nothing"""
        a = self.change()
        self.policy("auto")
        vision_hold.offer(self.task, "b" * 40, self.pr_base["oid"])   # what an older card showed
        vision_hold.asked(self.store, self.task)
        self.assertNotIn("vision_for", self.task, "not the pair held: nothing accepted")
        held, err, merged = self.pr_merge(a, accept=True)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"], self.at(a, vision_hold.WHY + "."))
        vision_hold.offer(self.task, a, self.pr_base["oid"])          # the card now
        vision_hold.asked(self.store, self.task)
        held, err, merged = self.pr_merge(a, accept=True)
        self.assertFalse(held, err)
        self.assertEqual(len(merged), 1)
        # anything but two whole commits is no pair
        self.assertIsNone(vision_hold.card_pair("abc", self.pr_base["oid"]))
        self.assertIsNone(vision_hold.card_pair(a, None))

    def test_merge_ask_me_first_s_accept_still_merges(self):
        a = self.change()
        self.patch(vision_hold, "mode", lambda s, t=None, space=None: ("accept", None))
        import shepherdr_task.settings as settings
        self.patch(settings, "merge_policy", lambda s, t: "ask")
        self.assertEqual(self.policy("ask"), "ask")
        vision_hold.asked(self.store, self.task)
        held, err, merged = self.pr_merge(a, accept=True)
        self.assertFalse(held, err)
        self.assertEqual(len(merged), 1)
        self.assertEqual(self.task["vision_for"], self.at(a), "for the pair GitHub showed at its merge")

    def test_merge_ask_me_first_s_retry_binds_only_a_checked_pair(self):
        """Codex's focused check: an earlier Accept ("now") reaching a retry at another pair binds it only once that
        pair's diff is checked: a vision change there holds, a clean one merges and is what the Accept is for"""
        a = self.commit(self.wt, "other work", "a.txt")
        self.patch(vision_hold, "mode", lambda s, t=None, space=None: ("accept", None))
        import shepherdr_task.settings as settings
        self.patch(settings, "merge_policy", lambda s, t: "ask")
        self.assertEqual(self.policy("ask"), "ask")
        vision_hold.asked(self.store, self.task)
        self.assertEqual(self.task["vision_for"], "now")
        b = self.change()   # pushed before the retry: GitHub shows b, a vision change
        held, err, merged = self.pr_merge(b)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"], self.at(b, vision_hold.WHY + "."))
        self.assertNotIn("vision_for", self.task, "the Accept was never bound to b")
        self.task.pop("vision_held")
        self.task["vision_for"] = "now"
        self.git(self.wt, "reset", "-q", "--hard", a)
        c = self.commit(self.wt, "more work", "c.txt")
        self.head()
        held, err, merged = self.pr_merge(c)
        self.assertFalse(held, err)
        self.assertEqual(len(merged), 1)
        self.assertEqual(self.task["vision_for"], self.at(c), "bound once c's diff was checked")

    def test_an_accept_for_another_pair_than_the_one_held_accepts_nothing(self):
        """asked(): a card's pair that isn't the one held now, or none, is no Accept"""
        b = self.change()
        self.policy("auto")
        held = self.task["vision_held"]
        self.task["vision_card"] = {"head": "1" * 40, "base": held["base"]}
        vision_hold.asked(self.store, self.task)
        self.assertNotIn("vision_for", self.task)
        vision_hold.asked(self.store, self.task)
        self.assertNotIn("vision_for", self.task)
        vision_hold.offer(self.task, held["head"], held["base"])
        vision_hold.asked(self.store, self.task)
        self.assertEqual(self.task["vision_for"], {"head": b, "base": held["base"]})

    def test_the_path_matches_in_any_case(self):
        """Codex's check: on a case-insensitive disk vision.md is VISION.md"""
        self.git(self.wt, "rm", "-q", "VISION.md")
        with open(os.path.join(self.wt, "vision.md"), "w") as f:
            f.write("another vision\n")
        self.git(self.wt, "add", "vision.md")
        self.git(self.wt, "commit", "-q", "-m", "lower case")
        self.assertEqual(self.policy("auto"), "ask")
        self.task.pop("vision_held")
        self.task["vision"]["path"] = "Vision.MD"
        self.git(self.wt, "reset", "-q", "--hard", "main")
        a = self.change()
        held, err, merged = self.pr_merge(a)
        self.assertEqual((err, merged), (vision_hold.HELD, []))

    def link_vision(self):
        """VISION.md becomes a link to docs/vision.md on main, and the task's branch takes it."""
        os.makedirs(os.path.join(self.main, "docs"))
        self.git(self.main, "mv", "VISION.md", "docs/vision.md")
        os.symlink("docs/vision.md", os.path.join(self.main, "VISION.md"))
        self.git(self.main, "add", "VISION.md")
        self.git(self.main, "commit", "-q", "-m", "the vision moves, linked")
        self.pr_base = self.github_base("main")
        self.git(self.wt, "merge", "-q", "--ff-only", "main")

    def test_a_linked_vision_file_holds_whatever_it_changes(self):
        """Codex's focused check: a vision file that is a link at the base or the head holds, with that reason, even
        when neither it nor its target changed (what a change does through it can't be read from its path)"""
        self.link_vision()
        a = self.commit(self.wt, "other work", "a.txt")
        self.head()
        held, err, merged = self.pr_merge(a)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"]["why"], vision_hold.LINKED + ".")

    def test_a_vision_file_made_a_link_at_the_head_holds(self):
        """the link only at the head (its base a plain file), named in another letter case"""
        os.makedirs(os.path.join(self.wt, "docs"))
        self.git(self.wt, "mv", "VISION.md", "docs/vision.md")
        os.symlink("docs/vision.md", os.path.join(self.wt, "vision.md"))
        self.git(self.wt, "add", "vision.md")
        self.git(self.wt, "commit", "-q", "-m", "linked")
        self.assertIs(vision_hold.changes(self.store, self.task, self.head(), "VISION.md"), vision_hold.LINK)

    def test_a_vision_file_inside_a_linked_folder_holds(self):
        """a folder on the vision path that is a link (docs -> notes) holds; a plain folder doesn't"""
        os.makedirs(os.path.join(self.main, "notes"))
        self.git(self.main, "mv", "VISION.md", "notes/VISION.md")
        os.symlink("notes", os.path.join(self.main, "docs"))
        self.git(self.main, "add", "docs")
        self.git(self.main, "commit", "-q", "-m", "a linked folder")
        head = self.git(self.main, "rev-parse", "HEAD")
        self.assertIs(vision_hold._linked(self.main, head, "docs/VISION.md"), True)
        self.assertIs(vision_hold._linked(self.main, head, "DOCS/vision.md"), True)
        self.assertIs(vision_hold._linked(self.main, head, "notes/VISION.md"), False)
        self.assertIs(vision_hold._linked(self.main, head, "nowhere/VISION.md"), False)
        self.assertIsNone(vision_hold._linked(self.main, "0" * 40, "docs/VISION.md"), "can't be read: holds")

    def test_a_link_s_target_is_read_whole_and_never_limited(self):
        """no cap on the links followed, and no trim of a target: there is no following any more"""
        self.assertFalse(hasattr(vision_hold, "watched_paths"))
        self.assertFalse(hasattr(vision_hold, "_link"))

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

    def test_a_base_commit_not_here_is_fetched_by_the_tick_never_at_the_merge(self):
        """final check: no fetch with the task list held. The merge waits (nothing parked), the tick's fetch_owed fetches
        it with the lock let go, and the next merge judges against it."""
        bare, other = os.path.join(self.root, "remote.git"), os.path.join(self.root, "other")
        self.git(self.root, "clone", "-q", "--bare", self.main, bare)
        self.git(self.main, "remote", "add", "origin", bare)
        self.git(self.root, "clone", "-q", bare, other)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(other, "config", k, v)
        self.git(other, "checkout", "-q", "-b", "release", "main~1")   # GitHub's release: before the vision file came
        oid = self.commit(other, "release work", "r.txt")
        self.git(other, "push", "-q", "origin", "release")
        self.git(self.main, "remote", "remove", "origin")
        self.git(self.main, "remote", "add", "origin", bare)   # fetched nothing yet: the commit isn't here
        a = self.commit(self.wt, "other work", "a.txt")
        self.head()
        self.task["auto_merge"] = "checks"
        self.pr_base = {"name": "release", "oid": oid}
        fetches = []
        real_git = vision_hold.git
        self.patch(vision_hold, "git", lambda cwd, *a: (fetches.append(a) if a[:1] == ("fetch",) else None, real_git(cwd, *a))[1])
        held, err, merged = self.pr_merge(a)
        self.assertTrue(held)
        self.assertTrue(err.startswith("Couldn't reach the base commit"), err)
        self.assertTrue(commands.merge_waits(err) and merge_guard.checks_wait(err), "tried again, nothing parked")
        self.assertEqual((merged, fetches), ([], []), "nothing fetched while the list is held")
        self.assertEqual(self.task["auto_merge"], "checks")
        self.assertNotIn("vision_held", self.task)
        self.assertEqual(self.task["vision_fetch"]["oid"], oid)
        let_go = []
        p = __import__("unittest.mock").mock.patch.object(self.store, "released", create=True,
                                                          new=lambda: (let_go.append(1), __import__("contextlib").nullcontext())[1])
        p.start()
        self.addCleanup(p.stop)
        vision_hold.fetch_owed(self.store)
        self.assertEqual(let_go, [], "final check: only a merge still waiting (a Ready task) is fetched for")
        self.assertNotIn("vision_fetch", self.task, "a task not waiting to merge: its reason dropped")
        self.task["state"] = "ready"
        self.assertTrue(self.pr_merge(a)[1].startswith("Couldn't reach the base commit"))   # owed again, Ready now
        vision_hold.fetch_owed(self.store)
        self.assertEqual(let_go, [1], "fetched with the list's lock let go")
        self.assertEqual(self.git(self.main, "rev-parse", "refs/remotes/origin/release"), oid)
        held, err, merged = self.pr_merge(a)
        self.assertTrue(held)
        self.assertEqual(err, vision_hold.HELD, "against GitHub's release it changes the vision file")
        self.assertNotIn("vision_fetch", self.task)

    def test_a_project_that_never_had_it_judges_each_pull_request_by_its_own_diff(self):
        """the decision on final check 2: always the pull request's own diff, never a history shortcut"""
        self.task["vision"] = {"state": "missing", "path": "docs/vision.md", "at": 1}
        a = self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.pr_merge(a)[0], False, "its diff leaves docs/vision.md alone")
        os.makedirs(os.path.join(self.wt, "docs"))
        b = self.change(rel="docs/vision.md")
        held, err, merged = self.pr_merge(b)
        self.assertEqual((err, merged), (vision_hold.HELD, []), "its diff adds it")

    def test_no_saved_snapshot_the_merge_guard_holds_its_own_diff_too(self):
        """Layer 17: a task with no vision kept, a pull request whose diff changes VISION.md: the one merge guard
        merges nothing; one whose diff leaves it alone merges."""
        self.task.pop("vision")
        a = self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.pr_merge(a)[0], False, "its diff leaves VISION.md alone")
        b = self.change()
        held, err, merged = self.pr_merge(b)
        self.assertEqual((err, merged), (vision_hold.HELD, []), "its diff changes VISION.md")

    def test_a_done_task_s_fetch_reason_is_dropped_and_never_fetched(self):
        """the decision on final check 2: a Done or closed task never fetches its base again"""
        let_go = []
        p = __import__("unittest.mock").mock.patch.object(self.store, "released", create=True,
                                                          new=lambda: (let_go.append(1), __import__("contextlib").nullcontext())[1])
        p.start()
        self.addCleanup(p.stop)
        for state in ("done", "closed"):
            self.task.update(state=state, auto_merge="checks", vision_fetch={"name": "release", "oid": "e" * 40, "since": 1})
            vision_hold.fetch_owed(self.store)
            self.assertNotIn("vision_fetch", self.task, state)
        # Codex's check: Ready and waiting to merge, but its pull request closed on GitHub (the tick's pr["closed"])
        self.task.update(state="ready", pr={**self.task["pr"], "closed": True}, vision_fetch={"name": "release", "oid": "e" * 40, "since": 1})
        vision_hold.fetch_owed(self.store)
        self.assertNotIn("vision_fetch", self.task, "a pull request closed on GitHub")
        self.assertEqual(let_go, [], "nothing fetched")

    def test_a_base_commit_never_fetched_parks_as_unread_in_time(self):
        a = self.change()
        self.pr_base = {"name": None, "oid": "e" * 40}
        held, err, merged = self.pr_merge(a)
        self.assertTrue(err.startswith("Couldn't reach"), err)
        self.assertNotIn("vision_held", self.task)
        self.task["vision_fetch"]["since"] = 0   # FETCH_GRACE_MS on: it never waits unseen
        held, err, merged = self.pr_merge(a)
        self.assertEqual(err, vision_hold.HELD)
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
            return True, '{"headRefOid": "' + "c" * 40 + '", "baseRefName": "release", "baseRefOid": "' + "a" * 40 + '"}', ""
        self.assertEqual(self._pr_base(self.task, gh), {"head": "c" * 40, "name": "release", "oid": "a" * 40})
        self.assertEqual(calls, [("pr", "view", "7", "--repo", "o/r", "--json", "headRefOid,baseRefName,baseRefOid")],
                         "its head and base read again, together, right before the merge")
        self.assertIsNone(self._pr_base(self.task, lambda *a: (False, "", "boom")))
        self.assertIsNone(self._pr_base(self.task, lambda *a: (True, "not json", "")))
        self.assertIsNone(self._pr_base(self.task, lambda *a: (True, '{"baseRefName": "main"}', "")), "no commit: unsaid")
        self.assertIsNone(self._pr_base(self.task, lambda *a: (True, '{"baseRefOid": "' + "a" * 40 + '"}', "")), "no head: unsaid")
        odd = self._pr_base(self.task, lambda *a: (True, '{"headRefOid": "' + "c" * 40 + '", "baseRefName": "--upload-pack=x", "baseRefOid": "' + "a" * 40 + '"}', ""))
        self.assertEqual(odd, {"head": "c" * 40, "name": None, "oid": "a" * 40}, "a name never fetched by when it reads as an option")

    def test_the_guard_merges_nothing_when_github_s_head_moved_since_its_view(self):
        """Codex's check: the head read again right before the merge, not the view's"""
        a = self.change()
        self.policy("auto")
        self.accept_card()
        c = self.commit(self.wt, "later", "c.txt")
        self.pr_base = {**self.github_base("main"), "head": c}
        held, err, merged = self.pr_merge(a, accept=True)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"], {"head": c, "base": self.pr_base["oid"], "why": vision_hold.WHY + "."})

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
        # GitHub not saying its base on that path: tried again, never its worker
        self.task.pop("vision_held")
        self.pr_base = None
        with mock.patch.object(commands, "pr_view", lambda t: v), mock.patch.object(commands, "note_checks", lambda *x: None), \
                mock.patch.object(commands.merge_guard, "read", lambda s, t, v: v), \
                mock.patch.object(commands.merge_guard, "note", lambda t, v: None), \
                mock.patch.object(commands.ghbudget, "held", lambda *x: None):
            err = commands._merge_now(self.store, self.task)
        self.assertTrue(err.startswith("Couldn't reach"), err)
        self.assertTrue(commands.merge_waits(err))
        self.assertNotIn("attention", self.task)

    args = Base._f.args

    def card(self):
        """`shepherdr-task accept` as the card sends it: the pair it shows (vision_held)."""
        h = self.task["vision_held"]
        return self.args(head=h["head"], base=h["base"])

    def parked_push(self):
        """Ready at a (Herdr pushed it), then its agent pushed b, a vision change, and the tick parked b."""
        a = self.commit(self.wt, "other work", "a.txt")
        self.assertEqual(self.policy("auto"), "auto")
        b = self.change()
        self.task.update(head=a, pushed={"sha": a, "at": 0}, auto_merge="auto", state="ready", ready_at=1)
        self.views, self.merges = [{"state": "OPEN", "headRefOid": b, "mergeable": "MERGEABLE", "statusCheckRollup": []}], []
        for name, value in (("pr_view", lambda t: self.views[0] if len(self.views) == 1 else self.views.pop(0)),
                            ("note_checks", lambda *x: None), ("merge_method", lambda repo: "--squash"),
                            ("gh", lambda *a, **k: (self.merges.append(a) if a[:2] == ("pr", "merge") else None, (True, "", ""))[1]),
                            ("watch_main", lambda *a: None), ("update_main", lambda *a: None),
                            ("drop_branch", lambda s, t: None), ("tell", lambda *a: self.fail("never its worker")),
                            ("finish", lambda s, t, even_if_busy=False: t.update(state="done"))):
            self.patch(commands, name, value)
        self.patch(commands.merge_guard, "read", lambda s, t, v: v)
        self.patch(commands.merge_guard, "note", lambda t, v: None)
        self.patch(commands.ghbudget, "held", lambda *x: None)
        self.assertEqual(commands._merge_now(self.store, self.task), vision_hold.HELD)
        self.assertEqual(self.task["vision_held"]["head"], b)
        return a, b

    def test_accept_merges_the_push_its_card_showed_held(self):
        """final check: `shepherdr-task accept` on the parked b merges b itself (GitHub still shows it), never back to its
        worker; upstream's pin to the commit pushed holds every other merge"""
        a, b = self.parked_push()
        self.views = [self.views[0], {"state": "MERGED", "headRefOid": b, "mergeCommit": {"oid": "f00"}}]
        commands.cmd_accept(self.card())
        self.assertEqual(self.task["state"], "done", (self.said, {k: self.task.get(k) for k in ("attention", "waits_why", "merge_failed", "auto_merge", "vision_pin", "vision_held")}))
        self.assertEqual(len(self.merges), 1)
        self.assertEqual(self.merges[0][self.merges[0].index("--match-head-commit") + 1], b)
        self.assertNotIn("attention", self.task)

    def test_accept_sends_the_card_s_pair_and_merges_only_at_it(self):
        """Codex's check: `shepherdr-task accept --head --base` (the card's click): a pair the card showed before merges
        nothing and the card shows the one held; the pair it shows now merges"""
        a, b = self.parked_push()
        self.assertEqual(self.task["vision_held"], self.at(b, vision_hold.WHY + "."))
        with self.assertRaisesRegex(Fail, "the pair its card shows now"):   # Codex's check: refused, nothing accepted
            commands.cmd_accept(self.args(head=a, base=self.pr_base["oid"]))   # an older card's pair
        self.assertEqual((self.merges, self.task["state"], self.task.get("accepted_at"), self.task.get("vision_for")), ([], "ready", None, None))
        self.assertEqual(self.task["vision_held"], self.at(b, vision_hold.WHY + "."), "the hold as it was")
        self.views = [self.views[0], {"state": "MERGED", "headRefOid": b, "mergeCommit": {"oid": "f00"}}]
        commands.cmd_accept(self.args(head=b, base=self.pr_base["oid"]))
        self.assertEqual(self.task["state"], "done")
        self.assertEqual(self.merges[0][self.merges[0].index("--match-head-commit") + 1], b)

    def test_accept_from_an_agent_s_terminal_is_refused(self):
        """Codex's focused check: a vision hold is the person's own Accept (dmalis/shepherdr#617's check): from an agent's
        terminal, even with the right pair, nothing is accepted, and an agent's accept sent elsewhere says so there"""
        a, b = self.parked_push()
        from shepherdr_task import launch
        self.patch(launch, "caller_labels", lambda: {"shepherdr.role": "worker", "shepherdr.task": "SD-1"})
        with self.assertRaisesRegex(Fail, "Only the person's own Accept"):
            commands.cmd_accept(self.card())
        self.assertEqual((self.merges, self.task["state"], self.task.get("accepted_at"), self.task.get("vision_for")),
                         ([], "ready", None, None))

    def test_an_agent_s_accept_of_any_vision_change_is_refused_in_any_merge_mode(self):
        """the Assistant's answer: Merge "ask me first", nothing held: an agent's Accept of a pull request that changes
        the vision file is refused, nothing accepted; one that leaves it alone goes on, binding no pair unchecked; the
        person's isn't refused"""
        from shepherdr_task import launch
        import shepherdr_task.settings as settings
        a, b = self.parked_push()
        for k in ("vision_held", "auto_merge", "waits_why"):
            self.task.pop(k, None)
        self.patch(settings, "merge_policy", lambda s, t: "ask")
        self.pr_base = {**self.pr_base, "head": b}
        self.patch(launch, "caller_labels", lambda: {"shepherdr.role": "worker", "shepherdr.task": "SD-1"})
        with self.assertRaisesRegex(Fail, "Only the person's own Accept merges a change"):
            commands.cmd_accept(self.args())
        self.assertEqual((self.merges, self.task["state"], self.task.get("accepted_at")), ([], "ready", None))
        self.assertNotIn("vision_agent", self.task)
        # GitHub at a, which leaves it alone: the agent's Accept is no vision Accept, so a push between binds nothing
        self.pr_base = {**self.pr_base, "head": a}
        self.assertIsNone(vision_hold.refused(self.store, self.task, self.args()))
        vision_hold.asked(self.store, self.task)
        self.assertEqual(self.task["vision_for"], "checked")
        self.pr_base = {**self.pr_base, "head": b}
        self.assertEqual(vision_hold.merge_hold(self.store, self.task, b, accept=True), vision_hold.HELD)
        self.assertEqual(self.task["vision_held"]["head"], b)
        # the person's own Accept still merges as before (test_merge_ask_me_first_s_accept_still_merges)
        self.patch(launch, "caller_labels", lambda: {})
        self.task.pop("vision_held")
        self.assertIsNone(vision_hold.refused(self.store, self.task, self.args()))

    def test_who_accepts_is_told_by_617_s_check(self):
        """by_person: overrides.kind of the calling terminal's labels; --by-agent is never the person"""
        from shepherdr_task import launch, overrides
        self.patch(launch, "caller_labels", lambda: {})
        seen = []
        self.patch(overrides, "kind", lambda labels: (seen.append(labels), "person")[1])
        self.assertTrue(vision_hold.by_person(self.args()))
        self.assertFalse(vision_hold.by_person(self.args(by_agent=True)))
        self.patch(overrides, "kind", lambda labels: "agent")
        self.assertFalse(vision_hold.by_person(self.args()))
        self.patch(overrides, "kind", lambda labels: "assistant")
        self.assertFalse(vision_hold.by_person(self.args()))

    def test_an_accept_without_the_pair_accepts_nothing(self):
        """Codex's focused check: every Accept sends the pair; without one, or half of one, nothing is accepted"""
        a, b = self.parked_push()
        for args in (self.args(), self.args(head=b), self.args(head=b, base="not-a-sha")):
            with self.assertRaisesRegex(Fail, "the pair its card shows now"):
                commands.cmd_accept(args)
            self.assertEqual((self.merges, self.task["state"], self.task.get("accepted_at")), ([], "ready", None))
        self.assertEqual(self.task["vision_held"], self.at(b, vision_hold.WHY + "."), "the hold as it was")

    def test_an_agent_s_accept_sent_on_says_so(self):
        """cli.main: an accept from an agent's terminal that goes to another machine or a job carries --by-agent"""
        from shepherdr_task import cli, feedback_page
        sent = []
        self.patch(feedback_page, "in_agent_terminal", lambda env=None: True)
        self.patch(cli, "remote", lambda machine, argv: (sent.append(argv), 0)[1])
        self.patch(sys, "argv", ["shepherdr-task", "--on", "vmb", "accept", "SD-1"])
        try:
            cli.main()
        except SystemExit:
            pass
        self.assertTrue(sent and "--by-agent" in sent[0], sent)

    def test_accept_while_checks_run_merges_that_push_once_they_pass(self):
        a, b = self.parked_push()
        running = [{"__typename": "CheckRun", "name": "check", "status": "IN_PROGRESS", "conclusion": ""}]
        self.views = [{**self.views[0], "statusCheckRollup": running}]
        self.patch(commands, "merge_checks", lambda t, v, now_=False: v)
        self.patch(commands, "pr_problem", lambda v: commands.CHECKS_RUNNING if v.get("statusCheckRollup") else None)
        commands.cmd_accept(self.card())
        self.assertEqual((self.task["state"], self.task.get("auto_merge"), self.merges), ("ready", "checks", []))
        # the tick's merge once they passed: at b, the risk taken with it, never its worker
        self.views = [{**self.views[0], "statusCheckRollup": []}, {"state": "MERGED", "headRefOid": b, "mergeCommit": {"oid": "f00"}}]
        self.assertIsNone(commands._merge_now(self.store, self.task))
        self.assertEqual(self.merges[0][self.merges[0].index("--match-head-commit") + 1], b)

    def test_accept_never_merges_a_newer_push_than_the_one_held(self):
        a, b = self.parked_push()
        c = self.commit(self.wt, "even later", "c.txt")   # still carries b's vision change
        self.views = [{**self.views[0], "headRefOid": c}]
        with self.assertRaises(SystemExit):   # the Accept says the hold, the task stays Ready
            commands.cmd_accept(self.card())
        self.assertEqual(self.merges, [], "GitHub at c: the Accept was of b")
        self.assertEqual(self.task["state"], "ready", "never back to its worker")
        self.assertEqual(self.task["vision_held"], self.at(c, vision_hold.WHY + "."), "held again, at c")
        self.assertNotIn("vision_for", self.task, "the Accept was for b's pair, never spent on c")
        self.assertIsNone(vision_hold.pin(self.task, {"headRefOid": c}))

    def test_accept_never_merges_the_earlier_commit_github_shows_again(self):
        """final check 2: b held, GitHub back at a: nothing accepted or merged; its card says it moved"""
        a, b = self.parked_push()
        self.views = [{**self.views[0], "headRefOid": a}]
        with self.assertRaises(SystemExit):
            commands.cmd_accept(self.card())
        self.assertEqual((self.merges, self.task["state"]), ([], "ready"))
        self.assertEqual(self.task["vision_held"], self.at(a, vision_hold.MOVED + "."), "the card shows the new pair")
        self.assertEqual(self.task["waits_why"], vision_hold.MOVED + ".", "its card says so")
        self.assertNotIn("vision_for", self.task)
        # the next Accept, of the commit the card shows now, merges it
        self.views = [self.views[0], {"state": "MERGED", "headRefOid": a, "mergeCommit": {"oid": "f00"}}]
        commands.cmd_accept(self.card())
        self.assertEqual(self.task["state"], "done")
        self.assertEqual(self.merges[0][self.merges[0].index("--match-head-commit") + 1], a)

    def test_accept_at_another_commit_keeps_the_hold_while_its_base_can_t_be_read(self):
        a, b = self.parked_push()
        c = self.commit(self.wt, "even later", "c.txt")
        self.views = [{**self.views[0], "headRefOid": c}]
        self.pr_base = None   # GitHub doesn't say its base just now
        with self.assertRaises(SystemExit):
            commands.cmd_accept(self.card())
        self.assertEqual((self.merges, self.task["state"]), ([], "ready"))
        self.assertEqual(self.task["vision_held"]["head"], b, "the hold isn't cleared")
        self.assertEqual(self.task["vision_for"]["head"], b, "the Accept kept: tried again once GitHub says")

    def test_a_merge_that_left_out_the_vision_file_its_base_had_is_held(self):
        """final check 2 (blocker): a branch that never had VISION.md merges its base and leaves the file out: GitHub's
        diff deletes it, though no commit on the branch's own line touched it"""
        self.git(self.wt, "checkout", "-q", "-b", "nofile", "main~1")
        self.commit(self.wt, "work", "w.txt")
        self.git(self.wt, "merge", "-q", "--no-commit", "--no-ff", "main")
        self.git(self.wt, "rm", "-q", "-f", "VISION.md")
        self.git(self.wt, "commit", "-q", "-m", "merge main, without the vision file")
        h = self.head()
        held, err, merged = self.pr_merge(h)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"]["why"], vision_hold.WHY + ".")

    def test_a_second_checkout_s_push_that_isn_t_here_holds_as_unread(self):
        """final check 2: another checkout re-added the vision file and pushed; that commit isn't here, so its diff
        can't be read and it waits"""
        held, err, merged = self.pr_merge("f" * 40)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertIn("couldn't read whether", self.task["vision_held"]["why"])

    def test_a_restack_of_the_accepted_commit_waits_for_an_accept_of_its_own_pair(self):
        """Codex's check (one rule): the Accept is for one exact pair; a restack is another pair, shown on its card"""
        a = self.change()
        self.task["vision_for"] = self.at(a)
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "main moves")
        self.git(self.wt, "rebase", "-q", "main")
        b = self.head()
        self.pr_base = self.github_base("main")
        self.task["moved_heads"] = [{"from": a, "to": b}]
        held, err, merged = self.pr_merge(b)
        self.assertEqual((err, merged), (vision_hold.HELD, []))
        self.assertEqual(self.task["vision_held"], self.at(b, vision_hold.WHY + "."))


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
        self.task["vision_for"] = self.at(self.head())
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
        from shepherdr_task import merge_gate   # layer 8: pr_merge asks the Merge gate's one list of holds
        self.assertIn("decide(", inspect.getsource(merge_guard.pr_merge))
        self.assertIn("vision_hold", inspect.getsource(merge_gate._vision))
        self.assertIn(merge_gate._vision, [h[3] for h in merge_gate.HOLDS if h != merge_gate.READ])
        # dmalis/shepherdr#730: ready's policy is landing.py's, which asks the vision hold for old and new tasks alike
        from shepherdr_task import landing
        self.assertIn("landing.policy", inspect.getsource(commands.finalize))
        self.assertEqual(inspect.getsource(landing.policy).count("vision_hold.policy"), 2)
        self.assertIn("vision_hold.asked", inspect.getsource(commands._merge_now))
        self.assertIn("vision_hold.settle", inspect.getsource(commands._merge_now))
        self.assertTrue(commands.merge_waits(vision_hold.HELD))


if __name__ == "__main__":
    unittest.main()
