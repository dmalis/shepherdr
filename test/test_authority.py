"""The authority keys' boundary (layer 10, part 10b; docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10b"):
Settings' save for the authority keys, under the conversation store's write lock, with the settings file's revision
and the store's copy. Through its interface (authority.save, ready, catch_up, copy) and the CLI's `_settings-save`;
the expected values are written here by hand.

Proof items of rebuild.md's layer 10 this file holds: a revocation and a settle share one lock (a settle commits wholly
before the save, or after it under the new value); a crash between the save and its copy refuses settles until the
revisions match; the settings keeper saving a stale whole file while Who decides changes keeps the new value."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import authority, outbox, settings_safe  # noqa: E402

ON = {"plugins_on": ["settlement"]}


class Boundary(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "settings.json")
        self.store = outbox.DbFile(os.path.join(self.dir, "store"))

    def put(self, d):
        with open(self.path, "w") as f:
            json.dump(d, f)

    def file(self):
        with open(self.path) as f:
            return json.load(f)

    def save(self, next, base=None, **kw):
        return authority.save(next, base, path=self.path, storage=self.store, **kw)


class Off(Boundary):
    def test_with_the_switch_off_a_write_is_as_before(self):
        self.put({"version": 1, "everywhere": {"tasks": {"decides": "person"}}})
        settings_safe.write(self.path, {"everywhere": {"tasks": {"decides": "assistant"}}})
        self.assertEqual(self.file(), {"everywhere": {"tasks": {"decides": "assistant"}}, "version": 1})
        self.assertIsNone(authority.copy(self.store))
        self.assertFalse(os.path.exists(self.store.path))

    def test_off_means_not_in_everywheres_plugins_on(self):
        self.put({"everywhere": {"plugins_on": ["outbox"]}})
        self.assertFalse(authority.on(self.path))
        self.put({"everywhere": {**ON, "plugins_off": ["settlement"]}})
        self.assertFalse(authority.on(self.path))
        self.put({"everywhere": ON})
        self.assertTrue(authority.on(self.path))


class Saves(Boundary):
    def setUp(self):
        super().setUp()
        self.put({"version": 1, "everywhere": {**ON, "tasks": {"decides": "person", "review": "on"}},
                  "repos": {"/r": {"tasks": {"merge": "ask"}}}})

    def test_the_developers_change_moves_its_key_and_raises_the_revision(self):
        base = self.file()
        nxt = json.loads(json.dumps(base))
        nxt["everywhere"]["tasks"]["decides"] = "assistant"
        self.assertEqual(self.save(nxt, base), 1)
        f = self.file()
        self.assertEqual(f["everywhere"]["tasks"]["decides"], "assistant")
        self.assertEqual(f["revision"], 1)
        self.assertEqual(authority.copy(self.store), {
            "revision": 1,
            "settings": {"everywhere": {"tasks": {"decides": "assistant"}}, "repos": {"/r": {"tasks": {"merge": "ask"}}}}})
        self.assertIsNone(authority.ready(self.path, self.store))

    def test_every_save_raises_the_revision_by_one(self):
        for want in (1, 2, 3):
            base = self.file()
            self.assertEqual(self.save(base, base), want)
        self.assertEqual(self.file()["revision"], 3)
        self.assertEqual(authority.copy(self.store)["revision"], 3)

    def test_a_whole_file_writer_with_no_base_never_moves_an_authority_key(self):
        # the settings keeper's stale whole file: Who decides changed since it took its copy, and Merge is gone from it
        stale = self.file()
        base = self.file()
        nxt = json.loads(json.dumps(base))
        nxt["everywhere"]["tasks"]["decides"] = "assistant"
        self.save(nxt, base)
        stale["everywhere"]["tasks"]["review"] = "off"
        del stale["repos"]["/r"]["tasks"]["merge"]
        stale["repos"]["/r"]["tasks"]["proof"] = "required"
        self.save(stale)
        f = self.file()
        self.assertEqual(f["everywhere"]["tasks"], {"decides": "assistant", "review": "off"}, "the new value kept")
        self.assertEqual(f["repos"]["/r"]["tasks"], {"merge": "ask", "proof": "required"})

    def test_only_the_writers_own_edits_move_a_key_the_rest_as_the_file_holds_them(self):
        # the sync read the file, then the page changed Who decides here, then the host's Merge comes in
        read = self.file()
        page = json.loads(json.dumps(read))
        page["everywhere"]["tasks"]["decides"] = "assistant"
        self.save(page, read)
        merged = json.loads(json.dumps(read))
        merged["repos"]["/r"]["tasks"]["merge"] = "checks"
        self.save(merged, read)
        f = self.file()
        self.assertEqual(f["everywhere"]["tasks"]["decides"], "assistant")
        self.assertEqual(f["repos"]["/r"]["tasks"]["merge"], "checks")

    def test_a_key_removed_by_its_writer_is_removed(self):
        base = self.file()
        nxt = json.loads(json.dumps(base))
        del nxt["repos"]
        self.save(nxt, base, allow=("repos//r",))
        self.assertNotIn("repos", self.file())
        self.assertEqual(authority.copy(self.store)["settings"], {"everywhere": {"tasks": {"decides": "person"}}})

    def test_the_safe_writes_rules_still_hold(self):
        base = self.file()
        with self.assertRaises(settings_safe.SettingsEmptied):
            self.save({"version": 1}, base)
        self.assertEqual(self.file()["repos"], {"/r": {"tasks": {"merge": "ask"}}})
        self.assertNotIn("revision", self.file())

    def test_the_safe_write_goes_through_the_boundary_when_on(self):
        # Triage and analytics write the whole file through settings_safe.write: no authority key moves
        d = self.file()
        d["everywhere"]["tasks"]["decides"] = "assistant"
        d["everywhere"]["analytics_off"] = True
        settings_safe.write(self.path, d, allow=("everywhere/analytics_off",), storage=self.store)
        f = self.file()
        self.assertEqual(f["everywhere"]["tasks"]["decides"], "person")
        self.assertTrue(f["everywhere"]["analytics_off"])
        self.assertEqual(f["revision"], 1)
        self.assertEqual(authority.copy(self.store)["revision"], 1)


class Review(Boundary):
    """The review round's blockers, each as it was found."""

    def test_a_synced_save_goes_through_with_the_older_peers_fence_up(self):
        self.put({"version": 1, "everywhere": {**ON, "tasks": {"decides": "assistant"}}})
        os.makedirs(f"{self.path}.sync-tmp")   # the fence (service/settings-keeper.ts fenceSync)
        os.makedirs(f"{self.path}.host-tmp")
        base = self.file()
        nxt = json.loads(json.dumps(base))
        nxt["everywhere"]["tasks"]["decides"] = "person"
        self.save(nxt, base, writer="sync", trusted=True)
        self.assertEqual(self.file()["everywhere"]["tasks"]["decides"], "person")
        self.assertTrue(os.path.isdir(f"{self.path}.sync-tmp"))

    def test_the_copy_resolves_as_the_file_does(self):
        from types import SimpleNamespace
        from shepherdr_task import settings
        # a legacy space on the project's folder reserves its decisions; Everywhere leaves them to the Assistant
        self.put({"version": 1, "here": "mini", "everywhere": {**ON, "tasks": {"decides": "assistant"}},
                  "spaces": {"sp0": {"folder": "/r", "name": "first"}, "sp1": {"folder": "/r", "tasks": {"decides": "person"}},
                             "sp2": {"folder": "/q", "tasks": {"decides": "person", "review": "off"}}}})
        base = self.file()
        self.save(base, base)
        c = authority.copy(self.store)["settings"]
        for folder, space in (("/r", None), ("/r", "sp1"), ("/q", None), ("/z", None)):
            s_ = SimpleNamespace(loc={"folder": folder})
            self.assertEqual(settings.settings_for(s_, space, c)["tasks"]["decides"],
                             settings.settings_for(s_, space, self.file())["tasks"]["decides"], (folder, space))
        self.assertEqual(settings.settings_for(SimpleNamespace(loc={"folder": "/r"}), "sp1", c)["tasks"]["decides"], "person")

    def test_a_save_is_confirmed_and_vouched_for(self):
        self.put({"version": 1, "everywhere": {**ON}})
        base = self.file()
        self.save(base, base)
        with open(self.path) as f:
            text = f.read()
        with open(f"{self.path}.sum") as f:
            self.assertEqual(f.read(), settings_safe.checksum(text) + "\n")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_an_older_peers_refused_writes_never_take_the_boundarys_history(self):
        self.put({"version": 1, "everywhere": {**ON, "n": 0}})
        for n in range(1, 4):
            d = self.file()
            d["everywhere"]["n"] = n
            self.save(d, d)
        # five refused runs of an older peer's script: each rotates .1 to .5 with the file as it is, then fails
        for _ in range(5):
            settings_safe.back_up(self.path)
        with open(f"{self.path}.kept.1") as f:
            self.assertEqual(json.load(f)["everywhere"]["n"], 2)
        with open(f"{self.path}.kept.3") as f:
            self.assertEqual(json.load(f)["everywhere"]["n"], 0)


class Crash(Boundary):
    def setUp(self):
        super().setUp()
        self.put({"version": 1, "everywhere": {**ON, "tasks": {"decides": "assistant"}}})
        base = self.file()
        self.save(base, base)

    def test_a_crash_between_the_save_and_its_copy_refuses_settles_until_the_revisions_match(self):
        base = self.file()
        nxt = json.loads(json.dumps(base))
        nxt["everywhere"]["tasks"]["decides"] = "person"
        self.store.commit_fault = True
        with self.assertRaises(authority.NotConfirmed):
            self.save(nxt, base)
        self.store.commit_fault = False
        self.assertEqual(self.file()["revision"], 2)
        self.assertEqual(authority.copy(self.store)["revision"], 1)
        self.assertEqual(authority.ready(self.path, self.store, repair=False), authority.BEING_APPLIED)
        self.assertEqual(authority.ready(self.path, self.store), authority.BEING_APPLIED, "refused, then caught up")
        self.assertIsNone(authority.ready(self.path, self.store))
        self.assertEqual(authority.copy(self.store), {"revision": 2,
                                                      "settings": {"everywhere": {"tasks": {"decides": "person"}}}})

    def test_a_save_made_with_the_switch_off_is_caught_up_too(self):
        d = self.file()
        d["everywhere"]["tasks"]["decides"] = "person"
        d["everywhere"]["plugins_on"] = []
        settings_safe.write(self.path, d)
        d["everywhere"]["plugins_on"] = ["settlement"]
        settings_safe.write(self.path, d, storage=self.store)   # the switch back on: a save made while it was off
        self.assertEqual(authority.ready(self.path, self.store), authority.BEING_APPLIED, "refused, then caught up")
        self.assertIsNone(authority.ready(self.path, self.store))
        self.assertEqual(authority.copy(self.store)["settings"], {"everywhere": {"tasks": {"decides": "person"}}})

    def test_an_edit_off_the_boundary_with_the_same_revision_is_not_ready(self):
        d = self.file()
        d["everywhere"]["tasks"]["decides"] = "person"
        self.put(d)   # a hand edit, its revision unchanged
        self.assertEqual(authority.ready(self.path, self.store), authority.BEING_APPLIED)
        self.assertIsNone(authority.ready(self.path, self.store))


class OneLock(Boundary):
    """A revocation's save waits for a settle that holds the store's write lock: the settle commits wholly before it,
    and a settle after it reads the new value."""

    def test_a_revocation_waits_for_a_settle_in_progress_and_the_next_settle_reads_it(self):
        self.put({"version": 1, "everywhere": {**ON, "tasks": {"decides": "assistant"}}})
        base = self.file()
        self.save(base, base)
        order, inside = [], threading.Event()

        def settle(db):
            inside.set()
            time.sleep(0.4)
            order.append(("settle", json.loads(db.execute("select keys from authority").fetchone()[0])))
        t = threading.Thread(target=lambda: self.store.transaction(settle))
        t.start()
        inside.wait(5)
        nxt = json.loads(json.dumps(base))
        nxt["everywhere"]["tasks"]["decides"] = "person"
        self.save(nxt, base)
        order.append(("saved", self.file()["everywhere"]["tasks"]["decides"]))
        t.join()
        self.assertEqual(order, [("settle", {"everywhere": {"tasks": {"decides": "assistant"}}}), ("saved", "person")])
        self.assertEqual(authority.copy(self.store)["settings"], {"everywhere": {"tasks": {"decides": "person"}}})


class Command(Boundary):
    """The service's way in: `shepherdr-task _settings-save`, JSON in, the revision out."""

    def run_cmd(self, payload):
        env = {**os.environ, "SHEPHERDR_TASK_STORE": self.store.folder}
        return subprocess.run([sys.executable, os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task"), "_settings-save"],
                              input=json.dumps(payload),
                              capture_output=True, text=True, env=env, timeout=60)

    def test_a_save_through_the_command(self):
        self.put({"version": 1, "everywhere": {**ON, "tasks": {"decides": "person"}}})
        base = self.file()
        nxt = json.loads(json.dumps(base))
        nxt["everywhere"]["tasks"]["decides"] = "assistant"
        r = self.run_cmd({"path": self.path, "next": nxt, "base": base, "writer": "page"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"ok": True, "revision": 1})
        self.assertEqual(self.file()["everywhere"]["tasks"]["decides"], "assistant")

    def test_a_refusal_says_why_and_changes_nothing(self):
        self.put({"version": 1, "everywhere": {**ON, "tasks": {"decides": "person"}}, "repos": {"/a": {"x": 1}, "/b": {"y": 1}}})
        r = self.run_cmd({"path": self.path, "next": {"version": 1}, "base": self.file(), "writer": "page"})
        self.assertEqual(r.returncode, 1)
        self.assertFalse(json.loads(r.stdout)["ok"])
        self.assertIn("would drop", json.loads(r.stdout)["error"])
        self.assertIn("repos", self.file())


class Expected(Command):
    """#928's follow-up: a setting request's Set saves with the value its card was asked over (`expect`), checked under
    the settings file's own lock in the same step as the write, with the switch on or off: a setting changed since is
    refused in words the developer reads, and nothing is written."""
    STALE = "This setting changed since the card showed: Review rounds is 2 now. Nothing was set."

    def setting(self, rounds, *, on, repo="/r"):
        self.put({"version": 1, "everywhere": {**(ON if on else {}), "tasks": {"decides": "person"}},
                  "repos": {repo: {"tasks": {"review_rounds": rounds}}}})

    def set_three(self, was, repo="/r", space=None):
        base = self.file()
        nxt = json.loads(json.dumps(base))
        nxt["repos"][repo]["tasks"]["review_rounds"] = 3
        return self.run_cmd({"path": self.path, "next": nxt, "base": base, "writer": "page",
                             "expect": {"key": "tasks.review_rounds", "was": was, "repo": repo, "space": space}})

    def test_the_value_it_was_asked_over_is_written(self):
        for on in (True, False):
            self.setting(1, on=on)
            r = self.set_three(1)
            self.assertEqual((r.returncode, json.loads(r.stdout)["ok"]), (0, True), r.stdout)
            self.assertEqual(self.file()["repos"]["/r"]["tasks"]["review_rounds"], 3)

    def test_a_setting_changed_since_is_refused_and_nothing_written(self):
        for on in (True, False):
            self.setting(2, on=on)
            before = self.file()
            r = self.set_three(1)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout), {"ok": False, "stale": True, "error": self.STALE})
            self.assertEqual(self.file(), before)

    def test_the_value_is_its_effective_one_and_another_machines_as_that_machine_reads_it(self):
        self.put({"version": 1, "everywhere": {"tasks": {"review_rounds": 2}}, "repos": {"vm:/r": {"tasks": {"review": "on"}}},
                  "machines": {"vm": {}}})
        # inherited from Everywhere: still 2, so a card asked over 1 is stale
        before = self.file()
        nxt = json.loads(json.dumps(before))
        nxt["repos"]["vm:/r"]["tasks"]["review_rounds"] = 3
        payload = {"path": self.path, "next": nxt, "base": before, "writer": "page",
                   "expect": {"key": "tasks.review_rounds", "was": 1, "repo": "vm:/r", "space": "sp1"}}
        self.assertEqual(json.loads(self.run_cmd(payload).stdout)["error"], self.STALE)
        self.assertEqual(self.file(), before)
        payload["expect"]["was"] = 2
        self.assertTrue(json.loads(self.run_cmd(payload).stdout)["ok"])
        self.assertEqual(self.file()["repos"]["vm:/r"]["tasks"]["review_rounds"], 3)

    def test_only_its_own_edit_is_written_over_the_file_as_it_is_now(self):
        """Its review: a draft read before another setting changed never puts that setting back."""
        for on in (True, False):
            self.put({"version": 1, "everywhere": {**(ON if on else {})}, "repos": {"/r": {"tasks": {"merge": "ask", "proof": True}}}})
            base = self.file()
            nxt = json.loads(json.dumps(base))
            nxt["repos"]["/r"]["tasks"]["merge"] = "checks"
            now = self.file()
            now["repos"]["/r"]["tasks"]["proof"] = False   # saved after the Set's draft was read
            self.put(now)
            r = self.run_cmd({"path": self.path, "next": nxt, "base": base, "writer": "page",
                              "expect": {"key": "tasks.merge", "was": "ask", "repo": "/r", "space": None}})
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertEqual(self.file()["repos"]["/r"]["tasks"], {"merge": "checks", "proof": False}, on)

    def test_a_set_past_its_deadline_writes_nothing(self):
        """Its review: the write must land while the card's claim still holds, or not at all (a slow machine link)."""
        for on in (True, False):
            self.setting(1, on=on)
            before = self.file()
            base = self.file()
            nxt = json.loads(json.dumps(base))
            nxt["repos"]["/r"]["tasks"]["review_rounds"] = 3
            r = self.run_cmd({"path": self.path, "next": nxt, "base": base, "writer": "page",
                              "expect": {"key": "tasks.review_rounds", "was": 1, "repo": "/r", "space": None,
                                         "until": int(time.time() * 1000) - 1}})
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout), {"ok": False, "stale": True, "error": "This Set took too long, so its "
                                                    "card may have changed meanwhile: read it again. Nothing was set."})
            self.assertEqual(self.file(), before)

    def test_a_set_with_no_base_is_refused(self):
        self.setting(1, on=False)
        r = self.run_cmd({"path": self.path, "next": self.file(), "writer": "page",
                          "expect": {"key": "tasks.review_rounds", "was": 1, "repo": "/r", "space": None}})
        self.assertEqual((r.returncode, json.loads(r.stdout)["ok"]), (1, False))

    def test_triage_and_analytics_saves_wait_for_the_files_lock(self):
        """Its review: with the switch off, the other writers of the file take the same lock as a Set's save, so none
        lands between its check and its write (the service's own saves run on its one thread, which a Set's save holds)."""
        from shepherdr_task import durable
        self.setting(1, on=False)
        done = threading.Event()
        lock = durable.Lock(f"{self.path}.lock")
        t = threading.Thread(target=lambda: (settings_safe.write(self.path, {**self.file(), "x": 1}), done.set()))
        t.start()
        self.assertFalse(done.wait(0.5))
        lock.close()
        self.assertTrue(done.wait(10))
        t.join()
        self.assertEqual(self.file()["x"], 1)

    def test_a_save_with_no_expected_value_is_as_before(self):
        self.setting(2, on=False)
        r = self.run_cmd({"path": self.path, "next": self.file(), "writer": "page", "expect": None})
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
