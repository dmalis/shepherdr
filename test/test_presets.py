"""Presets and Approvals (layer 17a, docs/specs/layers/17a-presets.md): a scope's preset fills each task setting it names
that the scope doesn't set itself, Prototype is Shepherdr's default preset on every file, and
Approvals (tasks.decides) is Auto by default. The expected values are in web/shared/presets.cases.json, written by hand;
service/presets.test.ts plays the same file through the page's older merge."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import assistant_settings  # noqa: E402
from shepherdr_task import authority  # noqa: E402
from shepherdr_task import effective_settings as es  # noqa: E402
from shepherdr_task import settings as settings_mod  # noqa: E402
from shepherdr_task import who_decides  # noqa: E402

with open(os.path.join(ROOT, "web", "shared", "presets.cases.json"), encoding="utf-8") as _f:
    CASES = json.load(_f)
F = CASES["repo"]
OLD_WORDS = {"everywhere": "Everywhere", "legacy": "machine", "project": "repo", "default": "default",
             "prototype": "Prototype preset", "live_product": "Live product preset"}


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="shepherdr-presets-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "settings.json")
        p = mock.patch.object(settings_mod, "SETTINGS", self.path)
        p.start()
        self.addCleanup(p.stop)

    def save(self, d):
        if os.path.exists(self.path):
            os.remove(self.path)
        if d:
            with open(self.path, "w") as f:
                json.dump(d, f)


class TheCases(Files):
    """Each case through the one reader (effective) and the tasks' reader (settings_for, setting_sources)."""

    def test_effective(self):
        for c in CASES["cases"]:
            with self.subTest(c["name"]):
                self.save(c["file"])
                r = es.read(self.path)
                for key, value, source in c["want"]:
                    e = es.effective(r, es.Repo(F), key)
                    self.assertEqual((e.value, e.source), (value, source), key)

    def test_which_presets_apply(self):
        for c in CASES["cases"]:
            with self.subTest(c["name"]):
                own = settings_mod.repo_own(c["file"], F)
                self.assertEqual([es.everywhere_preset(c["file"]), es.preset_of(own)], c["presets"])

    def test_the_tasks_reader_agrees(self):
        s = mock.Mock(loc={"folder": F})
        for c in CASES["cases"]:
            with self.subTest(c["name"]):
                self.save(c["file"])
                got, sources = settings_mod.settings_for(s), settings_mod.setting_sources(s)
                for key, value, source in c["want"]:
                    section, _, field = key.partition(".")
                    if field not in settings_mod.DEFAULTS[section] and value is None:
                        continue
                    if field in settings_mod.DEFAULTS[section]:
                        self.assertEqual(got[section][field], value, key)
                        self.assertEqual(sources[key], OLD_WORDS[source], key)

    def test_everywhere_s_own_table(self):
        self.save({})
        e = es.effective(es.read(self.path), es.Everywhere(), "tasks.proof")
        self.assertEqual((e.value, e.source), (False, "default"))
        self.save({"everywhere": {"tasks": {"preset": "live_product"}}})
        e = es.effective(es.read(self.path), es.Everywhere(), "tasks.review_rounds")
        self.assertEqual((e.value, e.source), (2, "live_product"))


class TheBrief(Files):
    """A brief's settings line says the preset set it."""

    def test_by_layer_names_the_preset(self):
        self.save({"repos": {F: {"tasks": {"preset": "live_product"}}}})
        s = mock.Mock(loc={"folder": F})
        self.assertEqual(settings_mod.by_layer(s, None, "tasks", "review_rounds", 2, 0), "live_product")
        self.assertEqual(settings_mod.SET_BY["live_product"], "the Live product preset")
        self.save({"everywhere": {"tasks": {"proof": False}}})
        self.assertEqual(settings_mod.by_layer(s, None, "tasks", "proof", False, True), "all")


class TheGates(Files):
    """Review round 1's blocker, its exact case: Everywhere's explicit Wait for my Accept, then Prototype on the repo.
    The vision hold and Merge still read the developer's values, not the preset's."""

    def test_a_repo_preset_never_loosens_everywhere_s_explicit_gates(self):
        from shepherdr_task import vision_hold
        s = mock.Mock(loc={"folder": F})
        self.save({"everywhere": {"tasks": {"vision_changes": "accept", "merge": "ask"}}})
        self.assertEqual(vision_hold.mode(s, {})[0], "accept")
        self.save({"everywhere": {"tasks": {"vision_changes": "accept", "merge": "ask"}}, "repos": {F: {"tasks": {"preset": "prototype"}}}})
        self.assertEqual(vision_hold.mode(s, {}), ("accept", "all"))
        self.assertEqual(settings_mod.merge_setting(s, {}), "ask")
        self.assertEqual(settings_mod.by_layer(s, None, "tasks", "merge", "ask", "checks"), "all")
        # a gate nobody set takes the repo's preset's (Live product: Wait for my Accept)
        self.save({"repos": {F: {"tasks": {"preset": "live_product"}}}})
        self.assertEqual(vision_hold.mode(s, {}), ("accept", "live_product"))

    def test_a_tasks_own_value_never_loosens_the_vision_gate(self):
        """Layer 17 (the gates hold on every path): a task's own --set vision_changes=merge never beats Wait for my
        Accept from its settings, explicit at any scope or a preset's gate; its own accept still asks more."""
        from shepherdr_task import vision_hold
        s = mock.Mock(loc={"folder": F})
        loose = {"set": {"vision_changes": "merge"}}
        for d, by in (({"repos": {F: {"tasks": {"vision_changes": "accept"}}}}, "repo"),
                      ({"everywhere": {"tasks": {"vision_changes": "accept"}}}, "all"),
                      ({"repos": {F: {"tasks": {"preset": "live_product"}}}}, "live_product")):
            with self.subTest(by):
                self.save(d)
                self.assertEqual(vision_hold.mode(s, loose), ("accept", by))
        self.save({})
        self.assertEqual(vision_hold.mode(s, {"set": {"vision_changes": "accept"}}), ("accept", "task"))
        self.assertEqual(vision_hold.mode(s, loose), ("merge", "task"))
        self.save({"repos": {F: {"tasks": {"vision_changes": "merge"}}}})
        self.assertEqual(vision_hold.mode(s, {"set": {"vision_changes": "accept"}}), ("accept", "task"))


class AnUnreadableFile(Files):
    """Review round 1: a settings file that can't be read never lets a task merge on Shepherdr's default."""

    def test_merge_waits_for_the_developer(self):
        s = mock.Mock(loc={"folder": F})
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertEqual(settings_mod.merge_setting(s, {}), "ask")
        self.assertEqual(settings_mod.merge_setting(s, {"set": {"merge": "checks"}}), "checks")   # its own --set still
        self.save({})
        self.assertFalse(settings_mod.settings_unreadable())
        self.assertEqual(settings_mod.merge_setting(s, {}), "checks")


class Approvals(Files):
    """Approvals (tasks.decides): Auto by default, an explicit value kept; a task started before the setting keeps the
    person's question tool, as its brief said."""

    def test_auto_by_default_and_an_explicit_value_kept(self):
        s = mock.Mock(loc={"folder": F})
        self.save({})
        self.assertEqual(who_decides.decides(s, {}, fresh=True)[0], "assistant")
        self.save({"everywhere": {"tasks": {"decides": "person"}}})
        self.assertEqual(who_decides.decides(s, {}, fresh=True), ("person", "all"))
        self.assertEqual(es.row("tasks.decides")["label"], "Approvals")
        self.assertEqual(es.words("tasks.decides", "assistant"), "Auto")
        self.assertEqual(es.words("tasks.decides", "person"), "Ask me")

    def test_an_older_task_keeps_the_person(self):
        s = mock.Mock(loc={"folder": F})
        self.save({})
        self.assertEqual(who_decides.decides(s, {"agents": ["w"]}), ("person", None))

    def test_no_preset_sets_it(self):
        for p in es.PRESETS.values():
            self.assertNotIn("tasks.decides", p["values"])


class TheAssistantHearsIt(Files):
    """The Assistant's settings block reads the same layers, presets among them."""

    def test_its_proof_and_review_lines_follow_the_preset(self):
        rs = {r["key"]: r for r in assistant_settings.rows(None, {}, folder=F)}
        self.assertEqual(rs["proof"]["value"], "off")
        self.assertEqual(rs["review"]["value"], "off")
        rs = {r["key"]: r for r in assistant_settings.rows(None, {"repos": {F: {"tasks": {"preset": "live_product"}}}}, folder=F)}
        self.assertEqual(rs["proof"]["value"], "on")
        self.assertEqual(rs["review"]["value"], "on")
        self.assertEqual(rs["preset"]["value"], "live_product")
        self.assertIn("advice, not enforced, and a repo's own rule (its AGENTS.md's, deploy too) wins: ", rs["preset"]["text"])
        # a value set by hand stays
        rs = {r["key"]: r for r in assistant_settings.rows(None, {"everywhere": {"tasks": {"proof": True}}}, folder=F)}
        self.assertEqual(rs["proof"]["value"], "on")
        self.assertEqual(rs["preset"]["value"], "prototype")


class TheAuthorityCopy(unittest.TestCase):
    """The authority keys' copy resolves as the file does: it carries each level's preset and the mark."""

    def test_the_copy_resolves_as_the_file(self):
        d = {"everywhere": {"tasks": {"decides": "person"}}, "repos": {F: {"tasks": {"preset": "live_product", "merge": "ask"}}},
             "spaces": {"sp1": {"folder": "/q", "tasks": {"preset": "prototype"}}}}
        copy = authority._scoped(d)
        s = mock.Mock(loc={"folder": F})
        q = mock.Mock(loc={"folder": "/q"})
        for who in (s, q):
            want, got = settings_mod.settings_for(who, d=d)["tasks"], settings_mod.settings_for(who, d=copy)["tasks"]
            for k in authority.FIELDS:
                self.assertEqual(got[k], want[k], k)


if __name__ == "__main__":
    unittest.main()
