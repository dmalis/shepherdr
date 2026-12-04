"""dmalis/shepherdr#848 phase 2 part 2 (docs/specs/channels.md, "Part 2: a project moves"): a project moves between
Stable and Insiders by one command, drain then switch, its records carried over, resuming after a crash at any step,
and back the same way.

Every test works on a throwaway home: two channels' task stores and settings files in a temp folder, a scratch git
repo, and a fake core per channel (its live terminals and its shared document). Never the person's install or projects.
"""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import channel, layout, need_rows, outbox, project_move as pm, store  # noqa: E402
from shepherdr_task.protocol_gen import Mark  # noqa: E402
from memory_ports import MemoryLists  # noqa: E402

PERSON = {"env": {}, "procs": [(100, "bash", {})], "live": False}   # the developer's own terminal


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class FakeCore:
    """A channel's core: its live terminals and the shared document, written at the version read."""

    def __init__(self, spaces=(), terminals=(), ident=None):
        self.value, self.version = {"spaces": [dict(s) for s in spaces], "pins": ["keep"]}, 1
        # herdr-core's own record of a live agent's terminal (hc get): the real agent word reads it
        self.live = [{"state": "live", "agent": "claude", "argv": ["claude"], "turn": 3, **k} for k in terminals]
        self.killed = []
        self.ident = ident or f"core-{id(self)}"

    def terminals(self):
        return [copy.deepcopy(k) for k in self.live]

    def working(self, k):
        return pm.busy(k)   # the real predicate, not a stand-in

    def identity(self):
        return self.ident

    def kill(self, address):
        self.killed.append(address)
        self.live = [k for k in self.live if k["address"] != address]

    def doc(self, name):
        assert name == "shepherdr"
        return copy.deepcopy(self.value), self.version

    def set_doc(self, name, value, version):
        if version != self.version:
            return False
        self.value, self.version = copy.deepcopy(value), self.version + 1
        return True


class Crash(Exception):
    pass


class Move(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="shep-move-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.repo = os.path.join(self.home, "proj")
        os.makedirs(os.path.join(self.repo, "web"))
        git("init", "-q", cwd=self.repo)
        self.other = os.path.join(self.home, "other")
        os.makedirs(self.other)
        git("init", "-q", cwd=self.other)
        self.stores = {n: os.path.join(self.home, n, "tasks") for n in ("stable", "insiders")}
        self.settings = {n: os.path.join(self.home, n, "settings.json") for n in ("stable", "insiders")}
        self.arts = {n: os.path.join(self.home, n, "artifacts") for n in ("stable", "insiders")}
        for d in self.stores.values():
            os.makedirs(d)
        spaces = [{"id": "sp1", "name": "proj", "folder": self.repo, "machine": None},
                  {"id": "sp2", "name": "other", "folder": self.other, "machine": None},
                  {"id": "sp1", "name": "proj on mac", "folder": self.repo, "machine": "mac"}]
        self.cores = {"stable": FakeCore(spaces, [
            {"address": "t1", "labels": {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1"}, "status": {"state": "idle"}},
            {"address": "t2", "labels": {"shepherdr.task": "proj#2", "shepherdr.role": "worker"}, "status": {"state": "idle"}},
            {"address": "t3", "labels": {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp2"}, "status": {"state": "working"}},
            {"address": "t4", "labels": {"shepherdr.task": "other#1"}, "status": {"state": "working"}}]),
            "insiders": FakeCore()}
        # the project's task list: two tasks, one set aside in its archive, a schedule and an open question
        arch = ".archive-0123456789ab.jsonl"
        line = (json.dumps({"task": {"id": 1, "title": "old", "state": "done"}}) + "\n").encode()
        with open(os.path.join(self.stores["stable"], arch), "wb") as f:
            f.write(line)
        self.write_list("stable", "proj.json", {
            "folder": self.repo, "prefix": "PRJ", "archive": arch, "archive_len": len(line),
            "tasks": [{"id": 2, "title": "a ready one", "state": "ready"}, {"id": 3, "title": "a todo", "state": "todo"}],
            "automations": [{"id": "a1", "title": "nightly", "when": {"every": "day"}}],
            "person_asks": [{"id": "q1", "question": "which colour?"}]})
        self.write_list("stable", "other.json", {"folder": self.other, "tasks": [{"id": 1, "state": "running"}]})
        self.write_settings("stable", {
            "everywhere": {"tasks": {"review": True}},
            "repos": {self.repo: {"tasks": {"review_rounds": 3}}, self.other: {"tasks": {"review_rounds": 1}}},
            "spaces": {"sp1": {"agents": {"reactions": False}}, "sp2": {"agents": {"reactions": True}}}})
        self.write_settings("insiders", {"everywhere": {"tasks": {"review": False}}})
        need_rows.raise_need({"id": "n1", "source": "alert", "why": "proj#2 needs you", "task": "proj#2"},
                             storage=need_rows.NeedsFile(self.stores["stable"]))
        need_rows.raise_need({"id": "n2", "source": "alert", "why": "other#1 needs you", "task": "other#1"},
                             storage=need_rows.NeedsFile(self.stores["stable"]))
        # part 3: a conversation kept as a record in each space (a worker's question, its mark moved since), and each
        # project's artifacts: its folder's index and every kept version's files
        self.say("PRJ-2", "sp1", self.repo)
        self.say("OTH-1", "sp2", self.other)
        outbox.mark("question:PRJ-2:1", "assistant:sp1", Mark.FAILED, storage=self.db("stable"))
        self.publish("stable", self.repo, "report-ab12", versions=2)
        self.publish("stable", self.other, "other-cd34", versions=1)

    # ---- helpers ----
    def write_list(self, ch, name, d):
        with open(os.path.join(self.stores[ch], name), "w") as f:
            json.dump(d, f)

    def read_list(self, ch, name):
        return store.read_list(os.path.join(self.stores[ch], name))

    def write_settings(self, ch, d):
        with open(self.settings[ch], "w") as f:
            json.dump(d, f)

    def read_settings(self, ch):
        with open(self.settings[ch]) as f:
            return json.load(f)

    def sides(self):
        return {n: pm.Side(n, self.stores[n], self.settings[n], self.cores[n], self.arts[n]) for n in ("stable", "insiders")}

    def db(self, ch):
        return outbox.DbFile(self.stores[ch])

    def say(self, ref, space, folder):
        prefix, n = ref.split("-")
        tasks = MemoryLists([{"folder": folder, "prefix": prefix, "tasks": [{"id": int(n), "title": "a", "space": space}]}])
        outbox.deliver(f"question:{ref}:1", "question", [f"assistant:{space}"], "Which?", re=f"task:{ref}",
                       sender=f"worker:{ref}", payload={"need": "decision", "title": "Which?"},
                       made="2026-12-01T09:12:00Z", tasks=tasks, storage=self.db("stable"))

    def conversations(self, ch, space):
        return outbox.messages_of(f"space:{space}", storage=self.db(ch))["conversations"]

    def publish(self, ch, folder, aid, versions):
        """An artifact as shepherdr-artifact keeps it: its folder's index, and each version's files by its id."""
        folder = os.path.realpath(folder)
        index = store.folder_store_path(folder, self.arts[ch])[1]
        d = store.read_list(index) or {"version": 1, "folder": folder, "kind": "repo", "name": os.path.basename(folder),
                                       "slug": os.path.basename(index)[:-5], "artifacts": []}
        d["artifacts"].insert(0, {"id": aid, "title": aid, "version": versions, "folder": folder,
                                  "versions": [{"v": v} for v in range(1, versions + 1)]})
        for v in range(1, versions + 1):
            vd = os.path.join(self.arts[ch], "files", aid, f"v{v}")
            os.makedirs(vd, exist_ok=True)
            with open(os.path.join(vd, "index.html"), "w") as f:
                f.write(f"<p>{aid} v{v}</p>")
        os.makedirs(self.arts[ch], exist_ok=True)
        with open(index, "w") as f:
            json.dump(d, f, indent=1)

    def artifacts(self, ch, folder):
        d = store.read_list(store.folder_store_path(os.path.realpath(folder), self.arts[ch])[1])
        return [a["id"] for a in d["artifacts"]] if isinstance(d, dict) else []

    def page(self, ch, aid, v):
        with open(os.path.join(self.arts[ch], "files", aid, f"v{v}", "index.html")) as f:
            return f.read()

    def move(self, to="insiders", folder=None, **kw):
        return pm.move(folder or self.repo, to, sides=self.sides(), **{**PERSON, **kw})

    def assert_on_insiders(self):
        self.assertEqual(git("config", "--local", "--get", "shepherdr.channel", cwd=self.repo), "insiders")
        moved = self.read_list("insiders", "proj.json")
        self.assertEqual([t["title"] for t in moved["tasks"]], ["a ready one", "a todo"])
        self.assertEqual(moved["automations"][0]["title"], "nightly")
        self.assertEqual(moved["person_asks"][0]["question"], "which colour?")
        # its archive came with it, read by the store's own reader
        self.assertEqual([t["title"] for t in store.set_aside_tasks(os.path.join(self.stores["insiders"], "proj.json"), moved)], ["old"])
        self.assertIsNone(self.read_list("stable", "proj.json"))
        self.assertEqual(self.read_list("stable", "other.json")["folder"], self.other)
        ins, st = self.read_settings("insiders"), self.read_settings("stable")
        self.assertEqual(ins["repos"], {self.repo: {"tasks": {"review_rounds": 3}}})
        self.assertEqual(ins["spaces"], {"sp1": {"agents": {"reactions": False}}})
        self.assertEqual(ins["everywhere"], {"tasks": {"review": False}})   # each channel's own
        self.assertEqual(st["repos"], {self.other: {"tasks": {"review_rounds": 1}}})
        self.assertEqual(st["spaces"], {"sp2": {"agents": {"reactions": True}}})
        self.assertEqual([r["id"] for r in need_rows.open_needs(need_rows.NeedsFile(self.stores["insiders"]))], ["n1"])
        self.assertEqual([r["id"] for r in need_rows.open_needs(need_rows.NeedsFile(self.stores["stable"]))], ["n2"])
        ins_spaces = self.cores["insiders"].value["spaces"]
        self.assertEqual([(s["id"], s["folder"]) for s in ins_spaces], [("sp1", self.repo)])
        self.assertEqual([(s["id"], s.get("machine")) for s in self.cores["stable"].value["spaces"]], [("sp2", None), ("sp1", "mac")])
        self.assertEqual(self.cores["stable"].value["pins"], ["keep"])
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", pm.RECORD)))
        self.assertNotIn("shepherdr.moving", git("config", "--local", "--list", cwd=self.repo))
        # part 3: the space's conversation, with its marks as they were, is Insiders' now, once; the other's stays
        [conv] = self.conversations("insiders", "sp1")
        self.assertEqual(conv["id"], "question:PRJ-2:1")
        self.assertEqual(conv["messages"][0]["marks"]["assistant:sp1"]["state"], Mark.FAILED.value)
        self.assertEqual(self.conversations("stable", "sp1"), [])
        self.assertEqual([c["id"] for c in self.conversations("stable", "sp2")], ["question:OTH-1:1"])
        self.assertEqual(self.conversations("insiders", "sp2"), [])
        # and its artifacts: the index and every version's files, read where Insiders reads them; the other's stay
        self.assertEqual(self.artifacts("insiders", self.repo), ["report-ab12"])
        self.assertEqual([self.page("insiders", "report-ab12", v) for v in (1, 2)], ["<p>report-ab12 v1</p>", "<p>report-ab12 v2</p>"])
        self.assertEqual(self.artifacts("stable", self.repo), [])
        self.assertFalse(os.path.exists(os.path.join(self.arts["stable"], "files", "report-ab12")))
        self.assertEqual(self.artifacts("stable", self.other), ["other-cd34"])
        self.assertEqual(self.page("stable", "other-cd34", 1), "<p>other-cd34 v1</p>")
        self.assertEqual(self.artifacts("insiders", self.other), [])

    # ---- the plan ----
    def test_the_plan_says_what_moves_and_which_agents_end_and_writes_nothing(self):
        before = self.read_list("stable", "proj.json")
        p = pm.plan(self.repo, "insiders", sides=self.sides())
        self.assertIsNone(p["refused"])
        self.assertEqual((p["from"], p["to"], p["tasks"], p["schedules"], p["questions"], p["needs"]),
                         ("stable", "insiders", 2, 1, 1, 1))
        self.assertEqual((p["conversations"], p["artifacts"]), (1, 1))
        self.assertEqual(sorted(p["settings"]), sorted([f"repos/{self.repo}", "spaces/sp1"]))
        self.assertEqual(p["agents"], ["the Assistant of space sp1", "the worker of task proj#2"])
        words = pm.plan_words(p)
        self.assertIn("These end in Shepherdr Stable: the Assistant of space sp1; the worker of task proj#2.", words)
        self.assertIn("neither goes on with its own conversation yet", words)
        self.assertIn("the worker of task proj#2", words)
        self.assertIn("Nothing moved yet", words)
        self.assertIn("1 conversation(s) kept as records, 1 artifact(s)", words)
        self.assertEqual(self.read_list("stable", "proj.json"), before)
        self.assertEqual(len(self.conversations("stable", "sp1")), 1)
        self.assertEqual(self.artifacts("stable", self.repo), ["report-ab12"])
        self.assertEqual(self.cores["stable"].killed, [])
        self.assertNotIn("shepherdr.moving", git("config", "--local", "--list", cwd=self.repo))

    def test_a_subfolder_names_its_repo(self):
        p = pm.plan(os.path.join(self.repo, "web"), "insiders", sides=self.sides())
        self.assertEqual(p["project"], os.path.realpath(self.repo))

    # ---- the move ----
    def test_a_project_moves_to_insiders_with_its_records(self):
        got = self.move()
        self.assertEqual(got["state"], "moved")
        self.assert_on_insiders()
        self.assertEqual(sorted(self.cores["stable"].killed), ["t1", "t2"])   # the project's only
        # the list taken out is kept aside, never deleted
        aside = os.path.join(self.stores["stable"], pm.MOVED)
        kept = [f for _, _, fs in os.walk(aside) for f in fs]
        self.assertIn("proj.json", kept)
        self.assertIn(".archive-0123456789ab.jsonl", kept)

    def test_back_is_the_same_move_the_other_way(self):
        self.move()
        got = self.move("stable")
        self.assertEqual(got["state"], "moved")
        self.assertNotIn("shepherdr.channel", git("config", "--local", "--list", cwd=self.repo))
        self.assertEqual([t["title"] for t in self.read_list("stable", "proj.json")["tasks"]], ["a ready one", "a todo"])
        self.assertIsNone(self.read_list("insiders", "proj.json"))
        self.assertEqual(self.read_settings("stable")["repos"][self.repo], {"tasks": {"review_rounds": 3}})
        self.assertNotIn(self.repo, self.read_settings("insiders").get("repos", {}))
        self.assertIn("sp1", [s["id"] for s in self.cores["stable"].value["spaces"] if not s.get("machine")])
        self.assertEqual(self.cores["insiders"].value["spaces"], [])
        self.assertIn("n1", [r["id"] for r in need_rows.open_needs(need_rows.NeedsFile(self.stores["stable"]))])
        # part 3: the conversation and the artifacts come back, once each, and leave Insiders
        [conv] = self.conversations("stable", "sp1")
        self.assertEqual(conv["messages"][0]["marks"]["assistant:sp1"]["state"], Mark.FAILED.value)
        self.assertEqual(self.conversations("insiders", "sp1"), [])
        self.assertEqual(sorted(c["id"] for c in outbox.messages_of(storage=self.db("stable"))["conversations"]),
                         ["question:OTH-1:1", "question:PRJ-2:1"])
        self.assertEqual(self.artifacts("stable", self.repo), ["report-ab12"])
        self.assertEqual(self.page("stable", "report-ab12", 2), "<p>report-ab12 v2</p>")
        self.assertEqual(self.artifacts("insiders", self.repo), [])
        self.assertFalse(os.path.exists(os.path.join(self.arts["insiders"], "files", "report-ab12")))

    def test_a_crash_after_any_step_resumes_to_the_same_end(self):
        for at in pm.STEPS:
            with self.subTest(at=at):
                self.tearDown_once()
                self.setUp()
                hit = []

                def stop(step, at=at):
                    if step == at and not hit:
                        hit.append(step)
                        raise Crash(step)
                with mock.patch.object(pm, "_after", stop):
                    with self.assertRaises(Crash):
                        self.move()
                    self.assertTrue(os.path.exists(os.path.join(self.repo, ".git", pm.RECORD)))
                    self.assertEqual(self.move()["state"], "moved")
                self.assert_on_insiders()

    def tearDown_once(self):
        shutil.rmtree(self.home, True)

    def test_a_crash_between_the_copy_and_setting_the_source_aside_resumes(self):
        real = pm._aside
        calls = []

        def once(*a):
            calls.append(a)
            if len(calls) == 1:
                raise Crash("aside")
            return real(*a)
        with mock.patch.object(pm, "_aside", once):
            with self.assertRaises(Crash):
                self.move()
            # Stable's list is still there and still the record until the move goes on: a change to it is carried
            d = self.read_list("stable", "proj.json")
            d["tasks"][1]["title"] = "a todo, edited"
            self.write_list("stable", "proj.json", d)
            self.assertEqual(self.move()["state"], "moved")
        self.assertEqual(self.read_list("insiders", "proj.json")["tasks"][1]["title"], "a todo, edited")

    # ---- drain ----
    def test_a_running_task_holds_the_move_and_nothing_new_starts_meanwhile(self):
        d = self.read_list("stable", "proj.json")
        d["tasks"][1]["state"] = "running"
        self.write_list("stable", "proj.json", d)
        got = self.move()
        self.assertEqual(got["state"], "draining")
        self.assertEqual(got["waits"], ["proj#3"])
        self.assertEqual(git("config", "--local", "--get", "shepherdr.moving", cwd=self.repo), "insiders")
        self.assertEqual(self.cores["stable"].killed, [])
        self.assertIsNotNone(self.read_list("stable", "proj.json"))
        with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "SHEPHERDR_ROOT"}, clear=True):
            self.assertEqual(channel.runs_here(self.repo),
                             "This project is moving to Shepherdr Insiders: it takes work again once the move is done.")
        d["tasks"][1]["state"] = "ready"
        self.write_list("stable", "proj.json", d)
        self.assertEqual(self.move()["state"], "moved")
        self.assert_on_insiders()

    def test_an_assistant_at_work_holds_the_move(self):
        self.cores["stable"].live[0]["status"] = {"state": "working"}
        got = self.move()
        self.assertEqual((got["state"], got["waits"]), ("draining", ["the Assistant of space sp1"]))

    def test_a_task_started_by_older_code_after_drain_sends_the_move_back_to_drain(self):
        """Stable's older code doesn't read the hold: the lists step looks again under the list's own lock."""
        real = pm._agents

        def start_one(ctx):
            out = real(ctx)
            d = self.read_list("stable", "proj.json")
            d["tasks"][1]["state"] = "running"
            self.write_list("stable", "proj.json", d)
            return out
        with mock.patch.dict(pm.STEP_FNS, {"agents": start_one}):
            got = self.move()
        self.assertEqual(got["state"], "draining")
        self.assertEqual(pm.record(os.path.join(self.repo, ".git"))["step"], "drain")
        self.assertIsNone(self.read_list("insiders", "proj.json"))

    def test_the_list_moves_under_the_lock_older_code_takes(self):
        path = os.path.join(self.stores["stable"], "proj.json")
        held = []
        real = pm._copy
        # another process taking the list's lock as every Shepherdr's Store does (flock, not waiting)
        probe = ("import fcntl, sys\nf = open(sys.argv[1], 'a')\ntry:\n    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                 "except OSError:\n    sys.exit(7)\n")

        def check(src, dst):
            held.append(subprocess.run([sys.executable, "-c", probe, store.lock_path(path)]).returncode == 7)
            return real(src, dst)
        with mock.patch.object(pm, "_copy", check):
            self.move()
        self.assertTrue(held and all(held))

    # ---- the review round's findings, each pinned ----
    def test_a_starting_or_asking_agent_holds_the_move_too(self):
        for rec in ({"turn": 0, "status": None}, {"status": {"state": "blocked"}}):
            with self.subTest(rec=rec):
                self.cores["stable"].live[0].update(rec)
                got = self.move()
                self.assertEqual((got["state"], self.cores["stable"].killed), ("draining", []))

    def test_a_space_made_while_the_move_drains_moves_too(self):
        d = self.read_list("stable", "proj.json")
        d["tasks"][1]["state"] = "running"
        self.write_list("stable", "proj.json", d)
        self.assertEqual(self.move()["state"], "draining")
        self.cores["stable"].value["spaces"].append({"id": "sp3", "name": "proj web", "folder": os.path.join(self.repo, "web"), "machine": None})
        s = self.read_settings("stable")
        s["spaces"]["sp3"] = {"agents": {"suggestions": False}}
        self.write_settings("stable", s)
        d["tasks"][1]["state"] = "ready"
        self.write_list("stable", "proj.json", d)
        self.assertEqual(self.move()["state"], "moved")
        self.assertEqual(sorted(s["id"] for s in self.cores["insiders"].value["spaces"]), ["sp1", "sp3"])
        self.assertIn("sp3", self.read_settings("insiders")["spaces"])

    def test_the_spaces_chat_history_moves_with_it(self):
        self.cores["stable"].value["chat.history"] = {"sp1": {"kind": "claude", "path": "/h/a.jsonl"}, "sp2": {"kind": "codex", "path": "/h/b.jsonl"}}
        self.move()
        self.assertEqual(self.cores["insiders"].value["chat.history"], {"sp1": {"kind": "claude", "path": "/h/a.jsonl"}})
        self.assertEqual(self.cores["stable"].value["chat.history"], {"sp2": {"kind": "codex", "path": "/h/b.jsonl"}})

    def test_kept_conversations_move_whatever_the_switch_says(self):
        """Part 3: what part 2 refused (a store keeping the spaces' conversations, the switch on) now moves."""
        s = self.read_settings("stable")
        s["everywhere"]["plugins_on"] = ["outbox"]
        self.write_settings("stable", s)
        self.assertIsNone(pm.plan(self.repo, "insiders", sides=self.sides())["refused"])
        self.assertEqual(self.move()["state"], "moved")
        self.assert_on_insiders()

    def test_a_message_recorded_while_the_move_carries_them_moves_too(self):
        real = outbox.carry_in
        calls = []

        def meanwhile(rows, storage=None):
            calls.append(1)
            if len(calls) == 1:   # between the copy into Insiders and the removal from Stable
                outbox.mark("question:PRJ-2:1", "assistant:sp1", Mark.PENDING, storage=self.db("stable"))
                self.say("PRJ-3", "sp1", self.repo)   # and a new one recorded for the space
            return real(rows, storage=storage)
        with mock.patch.object(outbox, "carry_in", meanwhile):
            self.assertEqual(self.move()["state"], "moved")
        convs = {c["id"]: c for c in self.conversations("insiders", "sp1")}
        self.assertEqual(sorted(convs), ["question:PRJ-2:1", "question:PRJ-3:1"])
        conv = convs["question:PRJ-2:1"]
        self.assertEqual(conv["messages"][0]["marks"]["assistant:sp1"]["state"], Mark.PENDING.value)
        self.assertEqual(self.conversations("stable", "sp1"), [])

    def test_a_crash_inside_the_artifacts_step_resumes_with_nothing_lost_or_doubled(self):
        self.publish("stable", self.repo, "plan-ef56", versions=1)
        real = pm._art_files
        calls = []

        def once(*a):
            calls.append(a)
            out = real(*a)
            if len(calls) == 1:
                raise Crash("between two artifacts")
            return out
        with mock.patch.object(pm, "_art_files", once):
            with self.assertRaises(Crash):
                self.move()
        self.assertEqual(self.move()["state"], "moved")
        self.assertEqual(sorted(self.artifacts("insiders", self.repo)), ["plan-ef56", "report-ab12"])
        self.assertEqual(self.page("insiders", "plan-ef56", 1), "<p>plan-ef56 v1</p>")
        self.assertEqual(self.artifacts("stable", self.repo), [])
        self.assertFalse(os.path.exists(os.path.join(self.arts["stable"], "files", "plan-ef56")))

    # ---- the review round's blockers, each pinned ----
    def test_a_hand_up_that_also_covers_another_projects_question_refuses_the_move(self):
        outbox.deliver("hand-up:sp1:1", "hand-up", ["developer"], "Both ask the same.", sender="assistant:sp1",
                       payload={"need": "decision", "title": "Which?", "covers": ["question:PRJ-2:1", "question:OTH-1:1"]},
                       made="2026-12-01T09:20:00Z", storage=self.db("stable"))
        p = pm.plan(self.repo, "insiders", sides=self.sides())
        self.assertIn("also covers another project's questions", p["refused"])
        with self.assertRaises(pm.Refused):
            self.move()
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", pm.RECORD)))
        # the other project's conversation keeps its hand-up
        self.assertIn("hand-up:sp1:1", [c["id"] for c in outbox.messages_of(storage=self.db("stable"))["conversations"]])

    def test_a_store_from_before_operations_moves_its_conversations(self):
        os.remove(os.path.join(self.stores["stable"], outbox.FILE))
        with mock.patch.object(outbox, "MIGRATIONS", outbox.MIGRATIONS[:1]):
            self.say("PRJ-2", "sp1", self.repo)
            self.say("OTH-1", "sp2", self.other)
        self.assertEqual(self.move()["state"], "moved")
        self.assertEqual([c["id"] for c in self.conversations("insiders", "sp1")], ["question:PRJ-2:1"])
        self.assertEqual(self.conversations("stable", "sp1"), [])

    def test_a_crash_while_a_copy_on_another_disk_is_removed_resumes_without_losing_a_version(self):
        """On another disk the files are copied, recorded whole, then removed: a removal cut short never costs the copy."""
        real_rename, real_rmtree = os.rename, shutil.rmtree
        src_files = os.path.join(self.arts["stable"], "files")
        cut = []

        def rename(a, b):
            if str(a).startswith(src_files):
                raise OSError(18, "Invalid cross-device link")   # EXDEV
            return real_rename(a, b)

        def rmtree(path, *a, **kw):
            if str(path).startswith(src_files) and not cut:
                cut.append(path)
                os.remove(os.path.join(path, "v1", "index.html"))   # part of the removal, then the crash
                raise Crash("removing the source")
            # the real removal only for a path strictly inside this test's own temp folder
            if not os.path.realpath(path).startswith(os.path.realpath(self.home) + os.sep):
                raise AssertionError(f"rmtree outside the test's folder: {path}")
            return real_rmtree(path, *a, **kw)
        with mock.patch.object(pm.os, "rename", rename), mock.patch.object(pm.shutil, "rmtree", rmtree):
            with self.assertRaises(Crash):
                self.move()
            self.assertEqual(self.move()["state"], "moved")
        self.assertEqual([self.page("insiders", "report-ab12", v) for v in (1, 2)], ["<p>report-ab12 v1</p>", "<p>report-ab12 v2</p>"])
        self.assertFalse(os.path.exists(os.path.join(src_files, "report-ab12")))

    def test_a_project_under_a_dot_folder_moves_its_artifacts_too(self):
        """shepherdr-artifact names ~/.config/x's index ".config-x.json": found by what it holds."""
        index = store.folder_store_path(os.path.realpath(self.repo), self.arts["stable"])[1]
        dotted = os.path.join(self.arts["stable"], ".config-proj.json")
        os.rename(index, dotted)
        self.assertEqual(pm.plan(self.repo, "insiders", sides=self.sides())["artifacts"], 1)
        self.move()
        self.assertEqual(self.artifacts("insiders", self.repo), ["report-ab12"])
        self.assertFalse(os.path.exists(dotted))

    def test_an_artifact_id_insiders_keeps_already_refuses_the_move(self):
        os.makedirs(os.path.join(self.arts["insiders"], "files", "report-ab12"))
        p = pm.plan(self.repo, "insiders", sides=self.sides())
        self.assertIn("already keeps an artifact report-ab12", p["refused"])
        with self.assertRaises(pm.Refused):
            self.move()
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", pm.RECORD)))
        self.assertEqual(self.artifacts("stable", self.repo), ["report-ab12"])

    def test_artifacts_insiders_keeps_for_the_folder_already_stay_beside_the_moved_ones(self):
        """Back to Stable after an artifact was published there meanwhile (Stable's older code doesn't read the line)."""
        self.move()
        self.publish("stable", self.repo, "late-0a0b", versions=1)
        self.move("stable")
        self.assertEqual(sorted(self.artifacts("stable", self.repo)), ["late-0a0b", "report-ab12"])

    def test_a_crash_between_the_copy_and_its_record_resumes(self):
        real = pm._sha
        with mock.patch.object(pm, "_sha", side_effect=Crash("after the copy")):
            with self.assertRaises(Crash):
                self.move()
        self.assertTrue(os.path.exists(os.path.join(self.stores["insiders"], "proj.json")))
        self.assertEqual(pm.record(os.path.join(self.repo, ".git")).get("writing"), "proj.json")
        self.assertIs(pm._sha, real)
        self.assertEqual(self.move()["state"], "moved")
        self.assert_on_insiders()

    def test_a_renamed_repo_moves_the_list_kept_under_its_id(self):
        git("config", "--local", "shepherdr.id", "pid-1", cwd=self.repo)
        d = self.read_list("stable", "proj.json")
        d.update(folder=os.path.join(self.home, "proj-old-name"), project_id="pid-1")
        self.write_list("stable", "proj.json", d)
        p = pm.plan(self.repo, "insiders", sides=self.sides())
        self.assertEqual((p["lists"], p["tasks"]), (["proj.json"], 2))
        self.move()
        self.assertEqual(self.read_list("insiders", "proj.json")["project_id"], "pid-1")
        self.assertIsNone(self.read_list("stable", "proj.json"))

    def test_a_setting_saved_while_the_move_carries_them_is_the_one_that_moves(self):
        from shepherdr_task import settings_safe
        real = settings_safe.write_checked
        calls = []

        def meanwhile(path, guard, **kw):
            calls.append(path)
            if len(calls) == 2:   # between the copy into Insiders and the removal from Stable
                s = self.read_settings("stable")
                s["repos"][self.repo] = {"tasks": {"review_rounds": 5}}
                self.write_settings("stable", s)
            return real(path, guard, **kw)
        with mock.patch.object(settings_safe, "write_checked", meanwhile):
            self.move()
        self.assertEqual(self.read_settings("insiders")["repos"][self.repo], {"tasks": {"review_rounds": 5}})
        self.assertNotIn(self.repo, self.read_settings("stable")["repos"])

    def test_one_core_behind_both_channels_is_refused_before_anything(self):
        self.cores["insiders"].ident = self.cores["stable"].ident
        with self.assertRaises(pm.Refused) as e:
            self.move()
        self.assertIn("cores can't be told apart", str(e.exception))
        self.assertEqual((self.cores["stable"].killed, len(self.cores["stable"].value["spaces"])), ([], 3))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", pm.RECORD)))

    def test_the_switch_waits_until_the_target_reads_the_lists(self):
        real = pm._spaces

        def break_copy(ctx):
            with open(os.path.join(self.stores["insiders"], "proj.json"), "w") as f:
                f.write("{not json")
            return real(ctx)
        with mock.patch.dict(pm.STEP_FNS, {"spaces": break_copy}):
            with self.assertRaises(pm.Fail) as e:
                self.move()
        self.assertIn("can't read the task list(s) proj.json", str(e.exception))
        self.assertNotIn("shepherdr.channel", git("config", "--local", "--list", cwd=self.repo))

    # ---- refusals ----
    def test_an_agents_terminal_is_refused_before_anything_is_written(self):
        for kw in ({"env": {"HC_TERMINAL_ID": "t9"}}, {"procs": [(1, "bash", {}), (2, "claude", {})]}, {"procs": None, "env": {"SHEPHERDR_CALLER_PROC": "/nonexistent"}}):
            with self.subTest(kw=kw):
                with self.assertRaises(pm.Refused) as e:
                    self.move(**kw)
                self.assertIn("Only the developer moves a project", str(e.exception))
                self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", pm.RECORD)))
                self.assertNotIn("shepherdr.moving", git("config", "--local", "--list", cwd=self.repo))

    def test_refusals_say_why_and_write_nothing(self):
        plain = os.path.join(self.home, "plain")
        os.makedirs(plain)
        with self.assertRaises(pm.Refused) as e:
            self.move(folder=plain)
        self.assertIn("isn't a git repo", str(e.exception))
        with self.assertRaises(pm.Refused) as e:
            self.move("stable")
        self.assertIn("runs on Shepherdr Stable already", str(e.exception))
        self.write_list("insiders", "proj.json", {"folder": self.repo, "tasks": []})
        with self.assertRaises(pm.Refused) as e:
            self.move()
        self.assertIn("already keeps a task list", str(e.exception))
        os.remove(os.path.join(self.stores["insiders"], "proj.json"))
        s = self.read_settings("stable")
        s["everywhere"]["plugins_on"] = ["settlement"]
        self.write_settings("stable", s)
        with self.assertRaises(pm.Refused) as e:
            self.move()
        self.assertIn("the settings boundary", str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", pm.RECORD)))
        self.assertIsNotNone(self.read_list("stable", "proj.json"))

    def test_a_move_under_way_is_finished_before_another(self):
        d = self.read_list("stable", "proj.json")
        d["tasks"][1]["state"] = "running"
        self.write_list("stable", "proj.json", d)
        self.move()
        with self.assertRaises(pm.Refused) as e:
            self.move("stable")
        self.assertIn("is under way: finish it first (--to insiders)", str(e.exception))

    def test_a_channel_not_installed_is_refused(self):
        with self.assertRaises(pm.Refused) as e:
            pm.side("insiders", home=self.home, env={})
        self.assertIn("isn't installed on this machine", str(e.exception))

    def test_both_channels_places_come_from_layout(self):
        root = layout.channel_root("insiders", self.home)
        layout.write_marker(root, "insiders")
        ins = pm.side("insiders", home=self.home, env={"HOME": self.home})
        self.assertEqual((ins.store, ins.settings, ins.core.session, ins.artifacts),
                         (os.path.join(root, "data", "tasks"), os.path.join(root, "config", "settings.json"), "shepherdr-insiders",
                          os.path.join(root, "data", "artifacts")))
        st = pm.side("stable", home=self.home, env={"HOME": self.home, "SHEPHERDR_ROOT": root, "SHEPHERDR_HOME": os.path.join(self.home, "sh")})
        self.assertEqual((st.store, st.core.session), (os.path.join(self.home, "sh", "data", "tasks"), "shepherdr"))


class Command(unittest.TestCase):
    """`shepherdr-task move-project`: the plan without --go, exit 3 while draining, 1 on a refusal."""
    setUp, sides, read_list, write_list = Move.setUp, Move.sides, Move.read_list, Move.write_list
    write_settings, db, say, publish = Move.write_settings, Move.db, Move.say, Move.publish

    def run_cmd(self, *argv):
        import argparse
        import contextlib
        import io
        sides = self.sides()
        out, code = io.StringIO(), 0
        with mock.patch.object(pm, "side", lambda name, home=None, env=None: sides[name]), \
                mock.patch.object(pm.caller_mod, "agent_caller", lambda *a, **k: None), contextlib.redirect_stdout(out):
            try:
                pm.cmd_move_project(argparse.Namespace(folder=argv[0], to=argv[2], go="--go" in argv, wait=0, json=False))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_the_command(self):
        code, said = self.run_cmd(self.repo, "--to", "insiders")
        self.assertEqual(code, 0)
        self.assertIn("Nothing moved yet", said)
        d = self.read_list("stable", "proj.json")
        d["tasks"][1]["state"] = "running"
        self.write_list("stable", "proj.json", d)
        code, said = self.run_cmd(self.repo, "--to", "insiders", "--go")
        self.assertEqual((code, "Draining: the move waits for proj#3" in said), (3, True))
        code, said = self.run_cmd(self.repo, "--to", "stable")
        self.assertEqual((code, "is under way" in said), (1, True))


class MovedHere(unittest.TestCase):
    """Under a channel's root, a project moved there by the developer's move is its own; a line set by hand isn't."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="shep-moved-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.root = layout.channel_root("insiders", self.home)
        layout.write_marker(self.root, "insiders")
        self.repo = os.path.join(self.home, "dev", "proj")
        os.makedirs(self.repo)
        git("init", "-q", cwd=self.repo)
        git("config", "--local", "shepherdr.channel", "insiders", cwd=self.repo)

    def test_moved_here_runs_here(self):
        env = {"SHEPHERDR_ROOT": self.root, "HOME": self.home}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(channel.runs_here(self.repo), "Shepherdr Insiders works only in ~/development/shepherdr-test.")
            with open(os.path.join(self.repo, ".git", pm.LAST), "w") as f:
                json.dump({"to": "insiders", "from": "stable"}, f)
            self.assertIsNone(channel.runs_here(self.repo))
            git("config", "--local", "--unset", "shepherdr.channel", cwd=self.repo)
            self.assertIsNotNone(channel.runs_here(self.repo))


if __name__ == "__main__":
    unittest.main()
