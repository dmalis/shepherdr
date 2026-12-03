"""Effective settings' read side (layer 3c, docs/specs/layers/3c-effective-settings.md): one declaration of every
setting (web/shared/settings-schema.json) and one merge, effective(), that names where each value comes from. The expected
values here are written by hand from the settings file each case saves, never taken from the code under test."""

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

from shepherdr_task import effective_settings as es  # noqa: E402
from shepherdr_task import settings as settings_mod  # noqa: E402

F = "/work/shop"


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="shepherdr-effective-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "settings.json")

    def save(self, d, path=None):
        with open(path or self.path, "w") as f:
            f.write(d if isinstance(d, str) else json.dumps(d))

    def at(self, d, key, subject=None):
        self.save(d)
        e = es.effective(es.read(self.path), subject or es.Repo(F), key)
        return e.value, e.source


class Sources(Files):
    """Each effective value names its source: task, brief, project, space, legacy, everywhere or default."""

    def test_nothing_saved_gives_the_default(self):
        self.assertEqual(self.at({}, "tasks.merge"), ("checks", "default"))   # #603: Shepherdr's defaults are Prototype's
        self.assertEqual(self.at({}, "tasks.must_fix"), ("major", "default"))
        self.assertEqual(self.at({}, "tasks.ask_after"), (5, "default"))

    def test_each_layer_alone(self):
        self.assertEqual(self.at({"everywhere": {"tasks": {"merge": "checks"}}}, "tasks.merge"), ("checks", "everywhere"))
        self.assertEqual(self.at({"machines": {"local": {"tasks": {"merge": "checks"}}}}, "tasks.merge"), ("checks", "legacy"))
        self.assertEqual(self.at({"repos": {F: {"tasks": {"merge": "ask"}}}}, "tasks.merge"), ("ask", "project"))

    def test_the_most_specific_wins(self):
        d = {"everywhere": {"tasks": {"merge": "checks", "must_fix": "minor"}},
             "machines": {"local": {"tasks": {"merge": "auto"}}},
             "repos": {F: {"tasks": {"merge": "ask"}}}}
        self.assertEqual(self.at(d, "tasks.merge"), ("ask", "project"))
        self.assertEqual(self.at(d, "tasks.must_fix"), ("minor", "everywhere"))

    def test_null_inherits_and_false_zero_and_empty_are_values(self):
        d = {"everywhere": {"tasks": {"proof": False, "review_rounds": 2, "start_notes": "Read the spec first."}},
             "repos": {F: {"tasks": {"proof": None, "review_rounds": 0, "start_notes": ""}}}}
        self.assertEqual(self.at(d, "tasks.proof"), (False, "everywhere"))
        self.assertEqual(self.at(d, "tasks.review_rounds"), (0, "project"))
        # the repo's "" start note is the repo's, as its tasks get it (a named fix: the page showed Everywhere's)
        self.assertEqual(self.at(d, "tasks.start_notes"), ("", "project"))

    def test_a_value_the_declaration_cant_read_counts_as_unset(self):
        d = {"everywhere": {"tasks": {"merge": "checks"}}, "repos": {F: {"tasks": {"merge": "sometimes", "must_fix": 7}}}}
        self.assertEqual(self.at(d, "tasks.merge"), ("checks", "everywhere"))
        self.assertEqual(self.at(d, "tasks.must_fix"), ("major", "default"))

    def test_merge_keeps_its_older_right_away_as_its_own_value(self):
        self.assertEqual(self.at({"everywhere": {"tasks": {"merge": "auto"}}}, "tasks.merge"), ("auto", "everywhere"))
        self.assertEqual(es.words("tasks.merge", "auto"), "Right away (older)")
        self.assertEqual(es.words("tasks.merge", "decides"), "Your Assistant decides")

    def test_late_after_reads_its_aliases_and_minutes(self):
        for saved in ("now", "right away", 0, 12):
            self.assertEqual(self.at({"repos": {F: {"tasks": {"ask_after": saved}}}}, "tasks.ask_after"), (saved, "project"))
        self.assertEqual(self.at({"repos": {F: {"tasks": {"ask_after": "soon"}}}}, "tasks.ask_after"), (5, "default"))

    def test_an_older_file_reads_the_space_on_the_folder_the_asking_one_first(self):
        d = {"spaces": {"a": {"folder": F, "tasks": {"merge": "checks"}}, "b": {"folder": F, "tasks": {"merge": "ask"}}}}
        self.assertEqual(self.at(d, "tasks.merge", es.Repo(F, space="b")), ("ask", "project"))
        self.assertEqual(self.at(d, "tasks.merge", es.Repo(F, space="a")), ("checks", "project"))

    def test_a_space_s_own_keys_come_from_the_space(self):
        d = {"everywhere": {"agents": {"reactions": False}}, "spaces": {"s1": {"folder": F, "agents": {"reactions": True}, "alerts": "muted"}}}
        self.assertEqual(self.at(d, "agents.reactions", es.Space("s1")), (True, "space"))
        self.assertEqual(self.at(d, "agents.reactions", es.Space("s2")), (False, "everywhere"))
        self.assertEqual(self.at(d, "alerts", es.Space("s1")), ("muted", "space"))
        self.assertEqual(self.at(d, "alerts", es.Space("s2")), ("on", "default"))

    def test_a_machine_s_limits(self):
        d = {"everywhere": {"machine": {"start_memory": 70}}, "machines": {"mini": {"machine": {"start_memory": 60}}}}
        self.assertEqual(self.at(d, "machine.start_memory", es.Machine("mini")), (60, "machine"))
        self.assertEqual(self.at(d, "machine.start_memory", es.Machine("vm")), (70, "everywhere"))

    def test_an_agent_pick_merges_field_by_field_and_names_each_field_s_source(self):
        d = {"everywhere": {"worker": {"agent": "claude", "model": "opus", "effort": "high"}},
             "repos": {F: {"worker": {"effort": "low"}}}}
        self.save(d)
        e = es.effective(es.read(self.path), es.Repo(F), "worker")
        self.assertEqual(e.value, {"agent": "claude", "model": "opus", "effort": "low"})
        self.assertEqual((e.source, e.fields), ("project", {"agent": "everywhere", "model": "everywhere", "effort": "project"}))

    def test_the_switch_is_off_unless_everywhere_turns_it_on(self):
        self.assertEqual(self.at({}, "rebuild.effective_settings", es.Everywhere()), (False, "default"))
        self.assertEqual(self.at({"everywhere": {"rebuild": {"effective_settings": True}}}, "rebuild.effective_settings",
                                 es.Everywhere()), (True, "everywhere"))


class RoundCap(Files):
    """The round cap a reviewed task gets with no count set comes from one place (#602, #588)."""

    def test_the_cap_is_the_declaration_s(self):
        row = next(r for r in es.ROWS if r["key"] == "tasks.review_rounds")
        self.assertEqual(es.round_cap(), row["when_on"])
        self.assertEqual(es.round_cap(), 3)

    def test_no_literal_cap_beside_review_rounds_in_the_engine(self):
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "settings.py")) as f:
            text = f.read()
        self.assertNotIn("else 3)", text)
        self.assertNotIn("else 3\n", text)


class Flips(Files):
    """Settings that flip to defaults, on the read side (#711): a file that can't be trusted never reads as defaults."""

    GOOD = {"everywhere": {"tasks": {"merge": "checks"}}, "repos": {F: {"tasks": {"must_fix": "blocker"}}, "/work/b": {"tasks": {"proof": False}}}}

    def keep_copy(self):
        self.save(self.GOOD, self.path + ".1")

    def test_a_first_run_reads_defaults(self):
        r = es.read(self.path)
        self.assertEqual(r.state, "fresh")
        self.assertEqual(es.effective(r, es.Repo(F), "tasks.merge"), es.Effective("checks", "default"))

    def test_a_good_file_reads_ok(self):
        self.save(self.GOOD)
        self.assertEqual(es.read(self.path).state, "ok")

    def test_unreadable_missing_emptied_or_wiped_never_reads_as_defaults(self):
        self.keep_copy()
        for case, text in (("unreadable", "{\"everywhere\": {"), ("not an object", "[]"), ("emptied", "{}"), ("wiped", json.dumps({"everywhere": {}})), ("missing", None)):
            with self.subTest(case):
                if text is None:
                    if os.path.exists(self.path):
                        os.remove(self.path)
                else:
                    self.save(text)
                r = es.read(self.path)
                self.assertIn(r.state, ("lost", "unreadable"))
                e = es.effective(r, es.Repo(F), "tasks.merge")
                self.assertEqual((e.value, e.source), (None, "unreadable"))

    def test_a_confirmed_reset_reads_its_defaults(self):
        from shepherdr_task import settings_safe
        self.keep_copy()
        self.save("{}")
        settings_safe.stamp(self.path, "{}")
        self.assertEqual(es.read(self.path).state, "ok")

    def test_config_says_the_file_couldn_t_be_read(self):
        self.save("{\"everywhere\": {")
        out, text = es.config_out(F, es.read(self.path))
        self.assertEqual(out["file"], "unreadable")
        self.assertIn("The settings file couldn't be read: these are Shepherdr's defaults, not yours.", text)
        self.save(self.GOOD)
        out, text = es.config_out(F, es.read(self.path))
        self.assertEqual(out["file"], "ok")
        self.assertNotIn("couldn't be read", text)

    def test_settings_pass_tells_nobody_while_the_file_can_t_be_read(self):
        from shepherdr_task import assistant_settings
        self.keep_copy()
        self.save("{\"everywhere\": {")
        with mock.patch.object(assistant_settings, "SETTINGS", self.path), \
             mock.patch.object(assistant_settings, "pass_due", return_value=True), \
             mock.patch.object(assistant_settings, "coordinators", side_effect=AssertionError("asked who to tell")):
            report = {}
            assistant_settings.settings_pass(report, {})
        self.assertEqual(report, {})


class ConfigOutput(Files):
    """config's old text and fields stay as they were; effective and file are new beside them."""

    def test_old_fields_and_text_from_the_one_read(self):
        self.save({"everywhere": {"tasks": {"merge": "checks"}}, "repos": {F: {"tasks": {"worktrees": False}, "worker": {"agent": "codex"}}}})
        out, text = es.config_out(F, es.read(self.path))
        self.assertEqual(out["folder"], F)
        self.assertEqual(out["settings"]["tasks"]["merge"], "checks")
        self.assertEqual(out["from"]["tasks.merge"], "Everywhere")
        self.assertEqual(out["from"]["tasks.worktrees"], "repo")
        self.assertEqual(out["from"]["worker"], "repo")
        self.assertEqual(out["from"]["tasks.must_fix"], "default")
        self.assertFalse(out["worktrees"])
        self.assertTrue(text.startswith(f"{F}: tasks work in the folder itself.\nSettings for its tasks (a task's own --set wins):\n"))
        self.assertIn('  tasks.merge: "checks" (Everywhere)', text)
        self.assertEqual(out["effective"]["tasks.merge"], {"value": "checks", "source": "everywhere", "kept_from": None})
        self.assertEqual(out["effective"]["tasks.worktrees"]["source"], "project")

    def test_the_same_as_settings_for_on_the_old_path(self):
        d = {"everywhere": {"tasks": {"merge": "checks", "proof": False}}, "repos": {F: {"tasks": {"worktrees": False}}}}
        self.save(d)
        s = mock.Mock(loc={"folder": F})
        with mock.patch.object(settings_mod, "SETTINGS", self.path):
            old = settings_mod.settings_for(s), settings_mod.setting_sources(s)
        out, _ = es.config_out(F, es.read(self.path))
        self.assertEqual((out["settings"], out["from"]), old)


class Declared(unittest.TestCase):
    """Every key read is declared, and the declaration's defaults are the engine's."""

    def test_defaults_match_the_engine_s(self):
        for section, vals in settings_mod.DEFAULTS.items():
            for k, v in (vals or {}).items():
                row = es.row(f"{section}.{k}")
                self.assertIsNotNone(row, f"{section}.{k} is not declared")
                self.assertEqual(row["default"], v, f"{section}.{k}")
            if not vals:
                self.assertIsNotNone(es.row(section), section)

    def test_the_generated_copy_is_the_json(self):
        with open(os.path.join(ROOT, "web", "shared", "settings-schema.json")) as f:
            self.assertEqual(json.load(f), es.DATA)

    def test_every_row_has_a_reader_or_a_later_layer(self):
        code = ""
        for folder in ("mods/tasks/bin/shepherdr_task", "service", "core", "web/src", "web/shared", "web/plugins"):
            for dirpath, _, files in os.walk(os.path.join(ROOT, folder)):
                for n in files:
                    if n.endswith((".py", ".ts", ".tsx", ".js")) and "test" not in n and n != "settings_schema_gen.py":
                        with open(os.path.join(dirpath, n), encoding="utf-8") as f:
                            code += f.read()
        for r in es.ROWS:
            if r.get("reader") or r["key"] == "rebuild.effective_settings":
                continue
            name = r["key"].split(".")[-1]
            self.assertIn(name, code, f"{r['key']}: no reader")

    def test_nothing_secret_is_shown_as_a_value(self):
        self.assertEqual({r["key"] for r in es.ROWS if r.get("shown") == "set"},
                         {"tasks.setup", "tasks.branch", "tasks.worktree_root", "tasks.accept_command", "tasks.claude_flags", "tasks.codex_flags"})


class Shown(Files):
    """table() gives every declared key that applies to a repo, so What applies here can't drop one; a value that may
    hold a command or a credential reaches it only as set or not."""

    def test_every_shown_key_is_in_a_repo_s_table(self):
        self.save({})
        t = es.table(es.read(self.path), es.Repo(F))
        # what a repo's tasks or its spaces get (Everywhere-only and machine rows have pages of their own)
        want = {r["key"] for r in es.ROWS if not r.get("retired") and not r.get("reader") and set(r["scopes"]) & {"repo", "space"}}
        self.assertEqual(want, set(t))
        self.assertIn("tasks.issue_required", t)

    def test_a_secret_reaches_the_page_only_as_set(self):
        self.save({"everywhere": {"tasks": {"setup": "TOKEN=hunter2 make", "accept_command": "curl -H 'Bearer hunter2'", "claude_flags": ["--api-key", "hunter2"]},
                                  "worker": {"agent": "claude", "argv": ["/opt/bin/claude", "--key", "hunter2"]}}})
        page = json.dumps(es.page_table(es.read(self.path), es.Repo(F)))
        self.assertNotIn("hunter2", page)
        self.assertNotIn("/opt/bin", page)
        t = es.page_table(es.read(self.path), es.Repo(F))
        self.assertEqual(t["tasks.setup"], {"value": True, "source": "everywhere", "kept_from": None, "shown": "set"})


if __name__ == "__main__":
    unittest.main()
