"""The e2e runner's setup driver, a whole setup run on fakes (dmalis/shepherdr#861, R's second part).

`Run.run_setup` plays one setup from the person's first words to its verdict. These tests run that real loop and judge on a
world of fakes: a clock that advances when the run sleeps, an hc whose terminals and screens a script changes, a service
whose task list a script changes, the person's API. What they check is what the report would say, never a helper on its
own: the gaps a Codex fix-check found in part 1 are gaps of the loop (when a setup may end, which agents it looks at, whose
card it reads), so only the loop shows them closed. Nothing here starts an agent, a service, hc or touches GitHub."""
import contextlib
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

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)

sys.path.insert(0, os.path.join(ROOT, "test", "e2e"))
import observe  # noqa: E402
from shepherdr_task import landing  # noqa: E402  (on the path observe puts it on)
import person as person_mod  # noqa: E402
import report  # noqa: E402
import run  # noqa: E402
import setups  # noqa: E402

GH = {"state": "MERGED", "head_matches": True, "checks": "success", "number": 7}
TRUST = "Do you trust the files?\n❯ 1. Yes, I trust this folder\n  2. No, exit\n"
HOOKS = "  Hooks need review\n  1 hook is new or changed.\n\n› 1. Review hooks\n  2. Trust all and continue\n"
MENU = ("● I added the task.\n  Teach auto mode about your environment?\n  ❯ Also scan shell history     on\n"
        "    Continue\n  ↑/↓ to navigate · Space to toggle · Esc to cancel\n")
BUSY = "● Working on it\n  esc to interrupt\n"
START = "def add(a, b):\n    return a + b\n"   # calc.py at the clone's start (test/e2e/project/calc.py's function)
T_NOW = 1_800_000_000_000   # the projection's now, ms

_PROJECTED = {}


def projected(snapshot):
    """snapshot.ts's own "asked" over a snapshot (Needs' needsYou and acceptOf, the module the run reads): the real
    projection, run once per distinct snapshot. Needs bun: only TheProjection runs it (the fork's tests run without
    bun; web/shared/needs.test.ts covers the projection in the bun job)."""
    key = json.dumps(snapshot, sort_keys=True)
    if key not in _PROJECTED:
        r = subprocess.run(["bun", os.path.join(ROOT, "test", "e2e", "snapshot.ts"), "--asked", str(T_NOW)], input=key,
                           capture_output=True, text=True, timeout=60, cwd=ROOT)
        assert r.returncode == 0, r.stderr
        _PROJECTED[key] = json.loads(r.stdout)
    return _PROJECTED[key]


class FakeTime:
    """A clock that moves only when the run sleeps, and lets the world change at its seconds."""
    def __init__(self, world):
        self.world, self.now = world, 1_800_000_000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        if self.now - self.world.start > 3 * 3600:
            raise AssertionError("the run was still going after three hours of fake time")
        self.world.step()

    strftime = staticmethod(__import__("time").strftime)


class World:
    """What the run sees of the throwaway: terminals and screens (hc), the task (list and store), the person's API."""
    def __init__(self, name):
        self.setup = setups.BY_NAME[name]
        self.tmp = tempfile.mkdtemp()
        self.clock = FakeTime(self)
        self.start = self.clock.now
        self.events, self.terms, self.screens, self.unreadable, self.needs = [], {}, {}, set(), []
        self.list_fails = lambda calls: False   # whether hc ls fails at its Nth call (1-based)
        self.ls_calls = 0
        self.fail_with = ("", 1)                # what a failing hc ls gives: (stdout, exit code)
        self.hc_calls, self.api, self.task, self.raw, self.task_calls = [], [], None, {}, []
        self.accept = {}   # the snapshot's asked.accept (snapshot.ts: Needs' acceptOf), {task id: {holds, does}}
        self.person = {}   # its asked.person (Needs' needsYou), {task id: [{id, source, hold, why}]}
        self.up = None     # a wait its Assistant handed up: (ask id, what), on the task's raw record for the projection
        self.alerts = []   # the service's alerts (service/push.ts), as the snapshot carries them
        self.setting_asks = []   # #928: the Assistants' setting requests (alert --ask --setting), as snapshot.personAsks
        self.looks = {}    # the ask module's answer per ask id (ask_wait.look, what `wait-for <id>` prints)
        self.look_fails = lambda ask_id: False   # whether `wait-for <id>` gives nothing at all right now
        self.commits = []  # the task branch's commits past the start, oldest first: [{sha, at (author time, s), text}]
        self.branch_unreadable = lambda: False   # whether git can't resolve the task branch right now
        self.branch_reads = []
        self.config = {"tasks": {"review_rounds": 1}}   # what `shepherdr-task config --json` reads (effective settings)
        self.config_from = {"tasks.review_rounds": "repo"}
        self.applies = [{"id": "rounds", "label": "Review rounds", "value": "1 round", "from": "repo"}]   # the page's rows
        self.slot_root = os.path.join(self.tmp, "slot")
        self.clone = os.path.join(self.slot_root, "e2e-" + name)
        os.makedirs(self.clone)
        os.makedirs(os.path.join(self.tmp, "store"))
        self.terminal("t1", "assistant", assistant=True)

    # ---- the script
    def at(self, seconds, fn):
        self.events.append([seconds, fn])

    def step(self):
        for ev in self.events:
            if ev[0] is not None and self.clock.now - self.start >= ev[0]:
                ev[0] = None
                ev[1](self)

    def terminal(self, addr, template="worker", screen=BUSY, status="working", assistant=False, **extra):
        self.terms[addr] = {"address": addr, "id": "i" + addr, "state": "live", "cwd": self.clone, "template": template,
                            "agent": "claude-code", "status": status, "_assistant": assistant, **extra}
        self.screens[addr] = screen

    def drop_key(self, addr, key):
        self.terms[addr].pop(key, None)

    def add_task(self, **kw):
        self.task = {"ref": "E-1", "key": "E-1", "id": "E-1", "title": "Add sub", "state": "running",
                     "status_text": "Working", "created": self.clock.now, **kw}
        self.raw = {"id": 1, "mode": "worktree", "branch": "task/e-1"}   # a task on its own branch: the Accept is a merge
        self.write_raw()

    def update(self, raw=None, accept=None, person=None, **kw):
        """What the Needs module answers for the task: `accept`, its Accept ({holds, does}); `person`, the whys of its
        needs that are the person's. False takes either away."""
        if accept is not None:
            self.accept = {"E-1": accept} if accept else {}
        if person is not None:
            self.person = {"E-1": [{"id": f"hold:{i}", "source": "hold", "why": why} for i, why in enumerate(person)]} if person else {}
        self.task.update(kw)
        self.raw.update(raw or {})
        self.write_raw()

    def ask(self, ask_id, q, prev=None):
        """The worker asks its Assistant (shepherdr-task ask): its record on the task, queued until its Assistant has it."""
        self.raw["ask"] = {"id": ask_id, "q": q, "at": self.clock.now * 1000, **({"prev": prev} if prev else {})}
        self.looks[ask_id] = {"wait": ask_id, "task": "x#1", "state": "queued"}
        self.write_raw()

    def look(self, ask_id, state, **more):
        self.looks[ask_id] = {"wait": ask_id, "task": "x#1", "state": state, **more}

    def answer(self, ask_id, words, **more):
        """The Assistant's answer, saved now (the ask module's answered_at, ms)."""
        self.look(ask_id, "answered", told_at=1, answer=words, answered_at=int(self.clock.now * 1000), **more)

    def hand_up(self, ask_id, what):
        """The Assistant hands the ask's wait up (alert --task --wait): the task's wait record says so, and Needs (the real
        projection) makes it the person's, as wait:<id>."""
        self.up = (ask_id, what)

    def commit(self, text, sha="c0ffee1234567", made=None):
        """The worker commits calc.py on its branch; `made` its author time (s), now by default."""
        made = int(self.clock.now if made is None else made)
        self.commits.append({"sha": sha, "at": made, "text": text})

    def raw_snapshot(self):
        """The service's snapshot as the projection reads it: one space whose Assistant runs, its task, the wait it
        handed up (with the inferred need its Assistant handles first, as the service makes it), and the alerts."""
        tasks, needs = [], []
        if self.task:
            t = {"id": "E-1", "name": "E-1", "place": "sp1", "status": "work", "at": T_NOW - 60_000}
            if self.up:
                ask_id, what = self.up
                t.update(status="need", wait={"id": ask_id, "gen": 1, "first": T_NOW - 30_000, "deadline": T_NOW + 3_600_000,
                                              "up": {"at": T_NOW - 30_000, "what": what, "lead": ask_id}})
                needs.append({"id": "attention", "chat": "E-1/worker", "place": "sp1", "task": "E-1", "at": T_NOW - 30_000,
                              "assistantFirst": True})
            tasks.append(t)
        return {"host": "mac", "machines": [{"machine": "mac", "name": "mac", "here": True, "status": "on"}],
                "places": [{"id": "sp1", "name": "sp1", "chat": "sp1/assistant", "machine": "mac", "shepherdr": "running"}],
                "tasks": tasks, "needs": needs, "alerts": list(self.alerts), "personAsks": [dict(a) for a in self.setting_asks]}

    def write_raw(self):
        with open(os.path.join(self.tmp, "store", "x-" + os.path.basename(self.clone) + ".json"), "w") as f:
            json.dump({"tasks": [self.raw]}, f)

    # ---- the boundaries the run reaches out through
    def hc(self, *args, **kw):
        self.hc_calls.append(args)
        if args[0] == "ls":
            if "--label" not in args:
                self.ls_calls += 1
                if self.list_fails(self.ls_calls):
                    return types.SimpleNamespace(stdout=self.fail_with[0], returncode=self.fail_with[1])
            rows = [{k: v for k, v in t.items() if not k.startswith("_")} for t in self.terms.values()
                    if "--label" not in args or t["_assistant"]]
            return types.SimpleNamespace(stdout=json.dumps({"terminals": rows}), returncode=0)
        if args[0] == "read":
            if args[1] in self.unreadable:
                return types.SimpleNamespace(stdout="", returncode=1)
            return types.SimpleNamespace(stdout=self.screens[args[1]], returncode=0)
        raise AssertionError(f"the run called hc {args}: it may only list and read")

    def tasks_cmd(self, folder, *args, timeout=120):
        self.task_calls.append(args)
        if args[0] == "wait-for":   # the ask module's answer (ask_wait.look), at once when it is final
            if self.look_fails(args[1]):
                return types.SimpleNamespace(stdout="", returncode=1)
            got = self.looks.get(args[1])
            return types.SimpleNamespace(stdout=json.dumps(got or {"wait": args[1], "state": "unknown", "why": "gone"}),
                                         returncode=0 if got and got["state"] in ("answered", "settled") else 3)
        if args[0] == "config":
            out = {"folder": folder, "settings": self.config, "from": self.config_from, "worktrees": True}
            return types.SimpleNamespace(stdout=json.dumps(out), returncode=0)
        out = {"tasks": [self.task] if self.task else []} if args[0] == "list" else {}
        return types.SimpleNamespace(stdout=json.dumps(out), returncode=0)

    def person_call(self, method, path, body=None, timeout=60):
        self.api.append((method, path, body))
        if path == "/api/spaces":
            return {"place": {"id": "sp1"}}
        if path.startswith("/api/chat"):
            return {"messages": []}
        kind = (body or {}).get("type")
        return {"send-state": {"state": "delivered"},
                "evidence": {"evidence": {"summary": "Added sub", "details": "- Not reviewed: no review ran"}}}.get(kind, {"ok": True})

    def branch_use(self, folder, branch, path, before=None):
        """Run.branch_use over the world's commits: the branch's head and file, and the commits that are not ancestors of
        `before` (a head the run read earlier; the start when it is none of the commits), oldest first, each with its own
        file text."""
        self.branch_reads.append((branch, path, before))
        if self.branch_unreadable():
            return None   # git can't resolve the branch: nothing observed
        if not self.commits:   # a branch still at the start: observed, no commits
            return {"head": "a" * 40, "text": START, "start": START, "before_text": START, "commits": []}
        shas = [c["sha"] for c in self.commits]
        at = shas.index(before) + 1 if before in shas else 0
        return {"head": shas[-1], "text": self.commits[-1]["text"], "start": START,
                "before_text": self.commits[at - 1]["text"] if at else START, "commits": [dict(c) for c in self.commits[at:]]}

    def asked_person(self):
        """What the projection makes of the world's raw snapshot (asked.person), in memory: a handed-up wait is the
        person's need wait:<ask id>, and an Assistant's alert about no task is no one's need. TheProjection checks this
        against the real projection (snapshot.ts) wherever bun is."""
        if not (self.task and self.up):
            return {}
        ask_id, what = self.up
        return {"E-1": [{"id": f"wait:{ask_id}", "source": "hand-up", "task": "E-1", "why": what}]}

    def asked_settings(self):
        """The projection's asked.settings, in memory: each setting request is the developer's (#928). TheProjection
        checks it against the real projection."""
        return [{"id": f"ask:{a['id']}", "key": a["setting"]["key"], "value": a["setting"]["value"], "was": a["setting"]["was"],
                 "project": a["setting"]["project"], "why": a["q"]} for a in self.setting_asks]

    def snapshot(self):
        """The snapshot the run reads: the in-memory projection of its hand-up and alerts, plus the Accept and the other
        needs some setups' tests give."""
        person = dict(self.person) if self.task else {}
        person.update(self.asked_person())
        return {"tasks": [{"id": "E-1"}] if self.task else [], "needs": self.needs,
                "config": {"repos": [{"key": self.clone, "folder": self.clone, "machine": None,
                                      "applies": [dict(a) for a in self.applies]}]},
                "asked": {"accept": dict(self.accept) if self.task else {}, "person": person,
                          **({"settings": self.asked_settings()} if self.setting_asks else {})}}

    def action_types(self):
        return [b.get("type") for m, p, b in self.api if p == "/api/action"]

    # ---- the run, built on those
    def make_run(self):
        """The real Run, built by its own constructor over a fake throwaway service, slot and scratch repo."""
        app = os.path.join(self.tmp, "app")
        os.makedirs(app)
        svc = types.SimpleNamespace(hc=self.hc, app=app, store=os.path.join(self.tmp, "store"), shep=self.tmp, token="tok",
                                    settings=os.path.join(self.tmp, "settings.json"), port=1, token_file=lambda: "tok")
        slot = types.SimpleNamespace(root=self.slot_root, worktrees=os.path.join(self.slot_root, "worktrees"),
                                     clone=lambda n: os.path.join(self.slot_root, "e2e-" + n))
        repo = types.SimpleNamespace(url="u", landed=lambda n, sha: dict(GH))
        with mock.patch("throwaway.Service", return_value=svc), mock.patch.object(run.slots, "record_throwaway"), \
                mock.patch.object(run.slots, "folders_in", return_value=[]), mock.patch.object(run, "tested_source", return_value=None):
            r = run.Run([self.setup], self.tmp, slot, repo=repo)
        r.person = person_mod.Person(1, "tok", app)
        r.person.call = self.person_call
        r.branch_use = self.branch_use
        r.task, r.snapshot = self.tasks_cmd, self.snapshot
        return r

    def play(self, setup=None):
        """The whole setup, as run.py plays it. -> (observed, run)."""
        r = self.make_run()
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(run, "time", self.clock), \
                mock.patch.object(observe, "time", self.clock), \
                mock.patch.object(run.slots, "ready_clone", lambda folder, url: "a" * 40):
            o = r.run_setup(setup or self.setup)
        self.run = r
        return o, r

    def hands_off_flow(self, ready=40, merged=60):
        """A task that is added, ready and merged by itself, with the Assistant running throughout."""
        self.at(15, lambda w: w.add_task())
        self.at(ready, lambda w: w.update(state="ready", status_text="Ready"))
        self.at(merged, lambda w: w.update(raw={"merged": True, "pr": {"number": 7, "head_sha": "abc"}}, state="done",
                                           merged=True))


def verdict(o):
    return setups.verdict_word(o.result)


class AWholeSetup(unittest.TestCase):
    def test_a_clean_run_passes_and_touches_nothing_but_the_service(self):
        w = World("hands-off")
        w.hands_off_flow()
        o, r = w.play()
        self.assertEqual((verdict(o), o.result[1]), ("PASS", "it landed with no person action"))
        self.assertLessEqual(set(w.action_types()), {"send", "send-state", "evidence"})
        self.assertEqual({c[0] for c in w.hc_calls}, {"ls", "read"})
        self.assertEqual(o.unresolved, [])


class ADialogOpensAfterTheMerge(unittest.TestCase):
    """Gap 1: the merge, then a blocked dialog: the setup used to end 60 s after the merge, before the 90 s hold."""
    def test_a_blocked_dialog_after_the_merge_is_waited_out_and_stops_the_run(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(70, lambda w: w.terminal("t2", screen=MENU, status="blocked"))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("t2", o.stopped_on_prompt["where"])
        self.assertEqual({c[0] for c in w.hc_calls}, {"ls", "read"}, "nothing answered it")

    def test_a_dialog_that_closes_before_its_hold_is_no_stop_and_the_run_then_passes(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(70, lambda w: w.terminal("t2", screen=MENU, status="blocked"))
        w.at(100, lambda w: w.terminal("t2", screen=BUSY, status="working"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")


class ATerminalWithNoAgentField(unittest.TestCase):
    """Gap 2 and 3: real hc terminals carry the agent as their foreground, not as a top-level field."""
    def terminal_as_hc_has_it(self, w, screen, status, foreground):
        w.terminal("t2", screen=screen, status=status, foreground={"name": foreground})
        w.drop_key("t2", "agent")

    def test_a_blocked_claude_with_no_agent_field_is_held_and_stops_the_run(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.terminal_as_hc_has_it(w, MENU, {"state": "blocked"}, "claude"))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("a screen it is held on", o.stopped_on_prompt["where"])

    def test_claudes_trust_prompt_with_no_agent_field_stops_at_once(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.terminal_as_hc_has_it(w, TRUST, "idle", "claude"))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("Claude Code's folder-trust prompt", o.stopped_on_prompt["where"])

    def test_codexs_hooks_review_screen_with_a_null_status_stops_the_run(self):
        for status in (None, {"app": "codex", "state": None}):
            w = World("hands-off")
            w.hands_off_flow()
            w.at(20, lambda w: self.terminal_as_hc_has_it(w, HOOKS, status, "codex"))
            o, r = w.play()
            self.assertEqual(verdict(o), "STOPPED ON A PROMPT", status)
            self.assertIn("Codex's hooks review screen", o.stopped_on_prompt["where"])

    def test_a_plain_shell_in_the_clone_is_no_agent_and_never_stops_the_run(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.terminal_as_hc_has_it(w, "$ \n", None, "zsh"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")


class TheCardThatNamesThePrompt(unittest.TestCase):
    """Gap 4: a Needs-you card counts only when it is for the terminal that holds the prompt."""
    @staticmethod
    def card(id, title, **question):
        """A Needs you card as the service's snapshot has it: its terminal is in its id (scr-<address>-<n>) or its
        question.terminalChat, its words in its question."""
        return {"id": id, "chat": "E-1/worker", "task": "E-1", "place": "sp1",
                "question": {"title": title, "press": True, **question}}

    def stopped_with(self, *cards):
        """A run whose t7 shows Claude's trust prompt, with these cards in the service's snapshot."""
        w = World("hands-off")
        w.needs = [json.loads(json.dumps(c).replace("@clone", w.clone)) for c in cards]   # a card's folder is the setup's clone
        w.at(15, lambda w: w.add_task(state="need"))
        w.at(20, lambda w: w.terminal("t7", screen=TRUST, status="blocked"))
        o, r = w.play()
        return o

    def findings(self, o):
        return [p["what"] for p in o.problems if "Needs you" in p["what"] or "didn't name" in p["what"]]

    TRUSTED = dict(trust={"cli": "Claude Code", "folder": "@clone", "matched": "@clone",
                          "waits": "Claude Code won't start until you trust this folder."},
                   choices=[{"label": "Yes, I trust this folder"}, {"label": "No, exit"}])

    def test_a_card_linked_to_this_terminal_is_enough(self):
        o = self.stopped_with(self.card("scr-t7-1", "Trust this folder?", **self.TRUSTED))
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertEqual(self.findings(o), [])

    def test_a_card_linked_to_another_terminal_does_not_count_but_the_right_one_does(self):
        o = self.stopped_with(self.card("scr-t8-1", "Select Model and Effort"), self.card("scr-t7-2", "Trust this folder?", **self.TRUSTED))
        self.assertEqual(self.findings(o), [])
        o = self.stopped_with(self.card("scr-t8-1", "Trust this folder?", **self.TRUSTED))
        self.assertEqual(len(self.findings(o)), 1)
        self.assertIn("stalled silently", self.findings(o)[0])

    def test_words_that_name_the_terminal_are_no_link_to_it(self):
        """A card's words are not its link: only the id or its terminal chat says which terminal it is for."""
        for card in (self.card("x", "Trust this folder? Answer it in t7", **self.TRUSTED),
                     self.card("scr-t70-1", "Trust this folder?", **self.TRUSTED),
                     self.card("scr-e2e-hands-off-1", "Trust this folder in e2e-hands-off", **self.TRUSTED)):
            self.assertEqual(len(self.findings(self.stopped_with(card))), 1, card["id"])

    def test_a_card_in_another_chat_that_links_its_terminal_counts(self):
        o = self.stopped_with(self.card("x", "Trust this folder?", terminalChat="t:t7", **self.TRUSTED))
        self.assertEqual(self.findings(o), [])

    def test_a_trust_card_that_names_another_folder_is_no_card_for_this_terminal(self):
        # the service matched it to none of its asker's folders: no `matched`
        other = dict(self.TRUSTED, trust={k: v for k, v in self.TRUSTED["trust"].items() if k != "matched"} | {"folder": "/somewhere/else"})
        o = self.stopped_with(self.card("scr-t7-1", "Trust this folder?", **other))
        self.assertEqual(len(self.findings(o)), 1)

    def test_a_trust_card_counts_by_the_folder_the_service_matched_it_to_never_by_a_path_the_runner_reads(self):
        """dmalis/shepherdr#861: Codex in a small terminal shortens its folder in the middle (<home>/…/shop/fix-the-cart);
        trust-tip's matcher places it in full (trust.matched), and that is what the runner compares with the terminal's."""
        shortened = lambda matched: dict(self.TRUSTED, trust={**self.TRUSTED["trust"], "matched": matched,
                                                             "folder": "/t…/slot/e2e-hands-off"})
        self.assertEqual(self.findings(self.stopped_with(self.card("scr-t7-1", "Trust this folder?", **shortened("@clone")))), [])
        # the service placed it in another folder of the same name: not this terminal's, however its shown path ends
        self.assertEqual(len(self.findings(self.stopped_with(self.card("scr-t7-1", "Trust this folder?",
                                                                       **shortened("/other/slot/e2e-hands-off"))))), 1)
        self.assertFalse(hasattr(observe, "same_folder"), "the runner has no path matcher of its own")

    SIGN_IN = "  Sign in with ChatGPT\n  Sign in with an API key\n"

    @staticmethod
    def sign_in(address, terminal=None, chat="p:sp1"):
        """The service's sign-in card: its own terminal (login.address), and what it opens (login.terminal): that terminal
        (t:<address>), or its own chat's key while the service routes that chat to it (compat.ts loginQuestion)."""
        return {"id": f"login-{address}", "chat": chat, "task": "E-1", "question": {"title": "Sign in to Codex", "login": {
            "how": "Choose how to sign in from its terminal.", "terminal": terminal or f"t:{address}", "address": address}}}

    def signed_out(self, *cards):
        """t7 shows Codex's sign-in screen, with these cards in the service's snapshot."""
        w = World("hands-off")
        w.needs = [json.loads(json.dumps(c)) for c in cards]
        w.at(15, lambda w: w.add_task(state="need"))
        w.at(20, lambda w: w.terminal("t7", screen=self.SIGN_IN, status="blocked"))
        o, r = w.play()
        return o

    def test_a_sign_in_card_links_its_terminal_in_its_login_data(self):
        self.assertEqual(self.findings(self.signed_out(self.sign_in("t7"))), [])
        self.assertEqual(len(self.findings(self.signed_out(self.sign_in("t8")))), 1, "another terminal's sign-in")
        # in its own chat: the service set the chat's key because it routes that chat to t7 now
        self.assertEqual(self.findings(self.signed_out(self.sign_in("t7", "E-1/worker", "E-1/worker"))), [])
        self.assertEqual(len(self.findings(self.signed_out(self.sign_in("t8", "E-1/worker", "E-1/worker")))), 1,
                         "the chat is routed to another terminal")
        # a card that names no terminal of its own links none, whatever chat it is in
        bare = self.sign_in("t7", "E-1/worker", "E-1/worker")
        del bare["question"]["login"]["address"]
        self.assertEqual(len(self.findings(self.signed_out(bare))), 1)

    def test_a_worker_chats_sign_in_card_counts_for_the_terminal_the_service_routes_it_to_now(self):
        """dmalis/shepherdr#861: t7 was the task's worker and is back at a shell, its chat routed to t8 now. The task's
        history (both in its agents) says nothing of where the chat goes: the card's own terminal does."""
        def run_with(card):
            w = World("hands-off")
            w.needs = [card]
            w.at(15, lambda w: (w.add_task(state="need"), w.update(raw={"agents": [{"address": "t7"}, {"address": "t8"}]})))
            # t7 listed first and a plain shell now; t8 on Codex's sign-in screen, not yet reported blocked
            w.at(20, lambda w: (w.terminal("t7", screen="$ ", status="idle", foreground={"name": "bash"}),
                                w.terminal("t8", screen=self.SIGN_IN, status="working")))
            return w.play()[0]
        o = run_with(self.sign_in("t8", "E-1/worker", "E-1/worker"))
        self.assertIn("t8", o.stopped_on_prompt["where"])
        self.assertEqual(self.findings(o), [], "the card for the terminal its chat goes to now")
        # a card the service made for t7, the former worker: no credit for t8's prompt
        self.assertEqual(len(self.findings(run_with(self.sign_in("t7", "E-1/worker", "E-1/worker")))), 1)
        self.assertFalse(hasattr(run.Run, "chats_of"), "the runner works out no chat's route itself")

    def test_the_assistants_own_sign_in_card_counts_though_the_prompt_came_before_its_address_was_known(self):
        w = World("hands-off")
        w.needs = [{"id": "login-9", "chat": "p:sp1", "question": {"title": "Sign in to Claude Code", "login": {
            "how": "Run /login in its terminal", "terminal": "p:sp1", "address": "t1"}}}]
        w.terminal("t1", "assistant", assistant=True, screen=self.SIGN_IN, status="blocked")   # signed out from its first moment
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("t1", o.stopped_on_prompt["where"])
        self.assertEqual(self.findings(o), [])

    def test_a_card_for_another_prompt_of_this_terminal_does_not_name_it(self):
        o = self.stopped_with(self.card("scr-t7-1", "Run: npm test", choices=[{"label": "Run"}]))
        self.assertEqual(len(self.findings(o)), 1)
        self.assertIn("didn't name the prompt", self.findings(o)[0])


class NoScriptedAccept(unittest.TestCase):
    """The runner never accepts a card for the developer: a setup whose story needs the Accept ends at that card."""
    def careful(self, merged=False):
        w = World("careful")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.update(raw={"reviews": [{"round": 1, "verdict": "passed"}]}, state="review", status_text="Review"))
        w.at(50, lambda w: w.update(state="ready", status="ready", status_text="Ready", needs="Waits for your Accept",
                                    raw={"waits_why": "Merge = ask the developer first"}, accept=self.MERGE,
                                    person=["Waits for you to merge it: tasks here merge only when you say so."]))
        return w

    MERGE = {"holds": ["merge-accept"], "does": "merge"}   # Needs' answer: the developer's merge hold, an Accept that merges

    def test_careful_ends_at_the_card_and_accepts_nothing(self):
        w = self.careful()
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertIsNone(o.result[0], "neither a pass nor a failure")
        self.assertNotIn("accept", w.action_types())
        self.assertEqual(o.person_actions, [])
        self.assertIn("closed" , " ".join(e["what"] for e in o.events), "an unmerged task is closed, as before")

    def test_ask_first_ends_at_its_hold_the_same_way(self):
        w = World("ask-first")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.update(raw={"reviews": [{"round": 1, "verdict": "passed"}]}, state="review", status_text="Review"))
        w.at(50, lambda w: w.update(state="ready", status="ready", status_text="Ready", needs="Waits for your Accept",
                                    raw={"waits_why": "Ask me first: the change matches division"}, accept=self.MERGE,
                                    person=["Ask me first: the change matches division"]))
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertNotIn("accept", w.action_types())

    def test_ask_first_with_no_review_recorded_is_no_such_verdict(self):
        w = World("ask-first")
        w.at(15, lambda w: w.add_task())
        w.at(50, lambda w: w.update(state="ready", status="ready", status_text="Ready", raw={"waits_why": "Ask me first: division"},
                                    accept=self.MERGE, person=["Ask me first: division"]))
        o, r = w.play()
        self.assertNotEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertIn("no review", o.result[1])

    def test_a_stored_ready_that_the_card_still_shows_as_working_is_not_the_accept(self):
        """The task's stored state can be ready while its card shows Working (checks pending): Needs answers no Accept for
        it, whatever its saved words say."""
        w = self.careful()
        w.events[-1][1] = lambda w: w.update(state="ready", status="working", status_text="Working", needs="Waits for your Accept",
                                             raw={"waits_why": "Merge = ask the developer first"})
        o, r = w.play()
        self.assertNotEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertIsNone(o.reached_accept)

    def test_a_branch_waiting_on_its_assistants_landing_decision_is_not_the_developers_accept(self):
        """dmalis/shepherdr#861: a Ready-looking branch whose saved words say it waits (its Assistant's landing decision,
        Merge = Your Assistant decides): the wait's owner is read from Needs, and it holds no Ready card of the developer's."""
        w = self.careful()
        w.events[-1][1] = lambda w: w.update(state="ready", status="ready", status_text="Ready", needs="Waits for a decision",
                                             raw={"waits_why": landing.MERGE_UNBOUND}, accept=False, person=False)
        o, r = w.play()
        self.assertIsNone(o.reached_accept)
        self.assertNotEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertEqual([x for x in o.waits if x.get("kind") == "card"], [], "no wait on the person: its words don't make one")
        self.assertFalse(hasattr(observe, "at_developers_accept"), "the runner has no Accept rule of its own")

    def test_a_long_landing_decision_of_the_assistants_is_waited_through_never_put_on_the_developer(self):
        """Ready for minutes on its Assistant's landing decision, then merged by it: Needs says no wait is the person's
        all along, so the run makes none up (no guess from a Ready card that sits) and keeps going until it lands."""
        w = World("hands-off")
        w.at(15, lambda w: w.add_task())
        w.at(40, lambda w: w.update(state="ready", status="ready", status_text="Ready", raw={"waits_why": landing.MERGE_UNBOUND}))
        w.at(340, lambda w: w.update(raw={"merged": True, "pr": {"number": 7, "head_sha": "abc"}}, state="done", merged=True))
        o, r = w.play()
        self.assertEqual(o.waits, [], "no wait on the person, of any kind")
        self.assertFalse(o.waited_for_person)
        self.assertEqual((verdict(o), o.result[1]), ("PASS", "it landed with no person action"))

    def test_the_developers_merge_hold_with_no_saved_words_is_their_accept_and_its_wait(self):
        """Needs answers the developer's merge hold, and the task saved no words of its own: the wait and its reason are
        the module's, so the story reaches the Accept."""
        w = self.careful()
        w.events[-1][1] = lambda w: w.update(state="ready", status="ready", status_text="Ready", accept=self.MERGE,
                                             person=["Waits for your Accept"])
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertEqual(o.wait_reason, "Waits for your Accept")
        self.assertNotIn("accept", w.action_types())

    def test_a_ready_card_for_marking_a_task_done_in_the_folder_is_not_the_accept(self):
        w = self.careful()
        # no branch: Needs holds its Ready card for the developer, and its Accept marks it done (ready-words.ts)
        w.events[-1][1] = lambda w: w.update(state="ready", status="ready", status_text="Ready", needs="Waits for your Accept",
                                             accept={"holds": ["merge-accept"], "does": "done"})
        o, r = w.play()
        self.assertIsNone(o.reached_accept)
        self.assertNotEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")

    def test_a_ready_card_for_closing_a_task_that_changed_nothing_is_not_the_accept(self):
        w = self.careful()
        w.events[-1][1] = lambda w: w.update(state="ready", status="ready", status_text="Ready", needs="Waits for you to close it",
                                             raw={"nothing_to_merge": True}, accept={"holds": ["merge-accept"], "does": "close"})
        o, r = w.play()
        self.assertIsNone(o.reached_accept)
        self.assertNotEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")

    def test_a_ready_card_with_no_hold_of_the_developers_is_not_the_accept(self):
        w = self.careful()
        w.events[-1][1] = lambda w: w.update(state="ready", status="ready", status_text="Ready", needs="Waits for your Accept")
        o, r = w.play()
        self.assertIsNone(o.reached_accept)

    def test_the_run_has_no_accept_of_its_own(self):
        self.assertFalse(hasattr(run.Run, "accept"))
        self.assertFalse(hasattr(person_mod.Person, "accept"))

    def test_a_ready_card_that_only_the_run_guessed_at_is_no_card_and_never_a_pass(self):
        w = World("careful")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.update(raw={"reviews": [{"round": 1, "verdict": "passed"}]}, state="ready", status="ready", status_text="Ready"))
        o, r = w.play()
        self.assertFalse(o.result[0] is True)
        self.assertNotEqual(verdict(o), "REACHED THE DEVELOPER'S ACCEPT")
        self.assertNotIn("accept", w.action_types())


class AnUnresolvedPromptCheckIsNeverAPass(unittest.TestCase):
    """One rule, in the judge every setup shares."""
    def test_a_screen_that_could_not_be_read_all_run_long_is_no_pass(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: (w.terminal("t2"), w.unreadable.add("t2")))
        o, r = w.play()
        self.assertNotEqual(verdict(o), "PASS")
        self.assertTrue(o.unresolved)
        self.assertEqual(verdict(o), "PROMPT CHECK UNRESOLVED")
        out = os.path.join(w.tmp, "out")
        report.write(out, [o], [], "x/y")
        with open(os.path.join(out, "report.md")) as f:
            self.assertIn("t2's screen couldn't be read", f.read())

    def test_a_screen_that_is_read_again_in_time_resolves_the_check(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: (w.terminal("t2"), w.unreadable.add("t2")))
        w.at(30, lambda w: w.unreadable.discard("t2"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")

    @staticmethod
    def card_file(w, qid, text, done=None):
        """An agent's card request as the service keeps it (data/chat-asks/req/<id>.json); `done`: its end or ans mark."""
        d = os.path.join(w.tmp, "app", "data", "chat-asks")
        os.makedirs(os.path.join(d, "req"), exist_ok=True)
        with open(os.path.join(d, "req", qid + ".json"), "w") as f:
            f.write(text)
        if done:
            os.makedirs(os.path.join(d, done), exist_ok=True)
            open(os.path.join(d, done, qid), "w").close()

    def test_a_card_that_could_not_be_read_is_an_open_prompt_never_no_card(self):
        """The Assistant's (t1) card request is there but can't be read: an open prompt check, named by its file, so the
        run can't pass, however the task lands."""
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.card_file(w, "t1.1.2", "{not json"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PROMPT CHECK UNRESOLVED")
        self.assertTrue(any("t1.1.2.json" in u and "couldn't be read" in u for u in o.unresolved), o.unresolved)

    def test_an_unreadable_card_that_ends_resolves_the_check(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.card_file(w, "t1.1.2", "{not json"))
        w.at(30, lambda w: self.card_file(w, "t1.1.2", "{not json", done="end"))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")
        # another setup's card is not this one's: not a check of this run
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: self.card_file(w, "t99.1.2", "{not json"))
        self.assertEqual(verdict(w.play()[0]), "PASS")

    def test_every_setups_judge_refuses_to_pass_over_one(self):
        o_args = dict(task="E-1", merged_at=60, landed_pr=GH, unproven=["x"], unresolved=["t2's screen couldn't be read"])
        for name, setup in setups.BY_NAME.items():
            o = observe.Observed(setup)
            for k, v in o_args.items():
                setattr(o, k, v)
            ok, why = setup["judge"](o)
            self.assertIsNot(ok, True, name)
            self.assertEqual(setups.verdict_word((ok, why)), "PROMPT CHECK UNRESOLVED", name)


class TheTerminalListFailsAsTheRunEnds(unittest.TestCase):
    """The terminal list is one look per check: a failure of it is never cleared by another list taken for something else."""
    def test_a_list_that_fails_from_some_point_on_never_passes(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.list_fails = lambda n: w.clock.now - w.start > 45      # from there on every list fails, the final scan's too
        o, r = w.play()
        self.assertNotEqual(verdict(o), "PASS")
        self.assertIn("hc's terminal list couldn't be read", o.unresolved)

    def finishing_with(self, w, fails):
        """The list calls of the final scan (from the first one `finish_setup` makes) fail as `fails(k)` says, k from 1."""
        finish = run.Run.finish_setup

        def finish_setup(self, *a, **kw):
            first = w.ls_calls + 1
            w.list_fails = lambda n: fails(n - first + 1)
            return finish(self, *a, **kw)
        return mock.patch.object(run.Run, "finish_setup", finish_setup)

    def test_a_final_scan_whose_lists_all_fail_never_passes_whatever_a_failure_looks_like(self):
        """A failing list gives no output, a JSON error, or an error body with a success exit: none is an empty scan."""
        for out in (("", 1), ('{"error":"connection closed"}', 1), ('{"error":"connection closed"}', 0), ("[]", 0), ('{"terminals": null}', 0)):
            w = World("hands-off")
            w.hands_off_flow()
            w.fail_with = out
            with self.finishing_with(w, lambda k: True):
                o, r = w.play()
            self.assertEqual(verdict(o), "PROMPT CHECK UNRESOLVED", out)
            self.assertIn("hc's terminal list couldn't be read", o.unresolved, out)

    def test_a_failed_list_that_a_real_scan_follows_is_resolved(self):
        """One failed list, then a list that is read and every screen checked: that is a scan, and the check closes."""
        w = World("hands-off")
        w.hands_off_flow()
        with self.finishing_with(w, lambda k: k == 1):
            o, r = w.play()
        self.assertEqual(verdict(o), "PASS")
        self.assertEqual(o.unresolved, [])

    def test_a_failed_list_keeps_a_hold_that_was_running(self):
        """A hold that began before a few lists failed goes on running through them: it is not forgotten with the agent."""
        w = World("hands-off")
        w.hands_off_flow()
        w.at(20, lambda w: w.terminal("t2", screen=MENU, status="blocked"))
        w.list_fails = lambda n: 20 <= w.clock.now - w.start <= 60
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")


class AShellStillRunningTheAgent(unittest.TestCase):
    def test_a_fish_whose_foreground_is_its_launch_command_is_checked(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(70, lambda w: (w.terminal("t2", screen=MENU, status="blocked",
                                       foreground={"name": "fish", "argv": ["fish", "-ic", "claude; exec fish -i"]}),
                            w.drop_key("t2", "agent")))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")

    def test_fish_with_its_long_command_option_is_checked_too(self):
        for argv in (["fish", "--command", "claude; exec fish -i"], ["fish", "--command=claude; exec fish -i"]):
            w = World("hands-off")
            w.hands_off_flow()
            w.at(70, lambda w, argv=argv: (w.terminal("t2", screen=MENU, status="blocked", foreground={"name": "fish", "argv": argv}),
                                           w.drop_key("t2", "agent")))
            o, r = w.play()
            self.assertEqual(verdict(o), "STOPPED ON A PROMPT", argv)

    def test_a_plain_interactive_shell_is_still_no_agent(self):
        w = World("hands-off")
        w.hands_off_flow()
        w.at(70, lambda w: (w.terminal("t2", screen="$ \n", status=None, foreground={"name": "fish", "argv": ["fish", "-i"]}),
                            w.drop_key("t2", "agent")))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")


class ADialogFirstSeenAtTheEnd(unittest.TestCase):
    def test_a_dialog_that_turns_up_on_the_final_look_is_waited_out_like_any_other(self):
        w = World("hands-off")
        w.hands_off_flow()
        finish = run.Run.finish_setup

        def finish_setup(self, *a, **kw):
            w.terminal("t2", screen=MENU, status="blocked")   # first seen by the setup's last look
            return finish(self, *a, **kw)
        with mock.patch.object(run.Run, "finish_setup", finish_setup):
            o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")
        self.assertIn("t2", o.stopped_on_prompt["where"])


class TheLastLookOwnsTheLastScan(unittest.TestCase):
    def test_the_setups_end_makes_no_scan_after_the_one_that_found_it_quiet(self):
        """Whatever scans after the one that closed every check could see a dialog for the first time and have no wait left."""
        w = World("hands-off")
        w.hands_off_flow()
        scans = []
        original, finish = run.Run.prompt_now, run.Run.finish_setup

        def finish_setup(self, *a, **kw):
            scans.append("finish")
            return finish(self, *a, **kw)

        def prompt_now(self, o):
            scans.append("scan")
            return original(self, o)
        with mock.patch.object(run.Run, "finish_setup", finish_setup), mock.patch.object(run.Run, "prompt_now", prompt_now):
            o, r = w.play()
        self.assertEqual(verdict(o), "PASS")
        self.assertEqual(scans[scans.index("finish"):], ["finish", "scan"], "one scan at the end, settle's, and no other")


class AVisibleWaitDoesNotCutAHoldShort(unittest.TestCase):
    def test_a_dialog_opened_just_before_the_wait_expires_is_still_waited_out(self):
        w = World("careful")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.update(raw={"reviews": [{"round": 1, "verdict": "passed"}]}, state="review", status_text="Review"))
        w.at(50, lambda w: w.update(state="ready", status_text="Ready", needs="Waits for your Accept",
                                    raw={"waits_why": "Merge = ask the developer first"}))   # a card the run reads as a wait, never at Accept
        w.at(50 + run.PERSON_WAIT_S - 20, lambda w: w.terminal("t2", screen=MENU, status="blocked"))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")


class AnOldReportNeverPassesAgain(unittest.TestCase):
    def test_a_saved_pass_with_no_record_of_its_prompt_checks_is_not_proven(self):
        o = observe.Observed(setups.BY_NAME["hands-off"])
        o.task, o.merged_at, o.landed_pr = "E-1", 60, GH
        saved = o.as_dict()
        del saved["unresolved"]
        saved["result"] = {"pass": True, "why": "it landed with no person action"}
        judged = report.rejudge(saved)
        self.assertIsNone(judged["result"]["pass"])
        self.assertEqual(setups.verdict_word((judged["result"]["pass"], judged["result"]["why"])), "NOT PROVEN (OLD RUN)")
        self.assertEqual(judged["result_then"], {"pass": True, "why": "it landed with no person action"})
        saved["unresolved"] = []
        self.assertTrue(report.rejudge(saved)["result"]["pass"], "a run that did record its checks keeps its pass")


class ARerunNeverInheritsAnEarlierRunsPullRequest(unittest.TestCase):
    def test_each_runs_task_branches_carry_that_runs_own_suffix(self):
        branches = []
        for _ in range(2):
            w = World("hands-off")
            w.hands_off_flow()
            o, r = w.play()
            branches.append(r.settings["repos"][w.clone]["tasks"]["branch"])
            self.assertTrue(branches[-1].startswith("task/{slug}-"))
        self.assertEqual(len(set(branches)), 2, "two runs never name a task's branch alike")


Q1, Q2 = "a" * 16, "b" * 16   # two typed asks' ids (shepherdr-task ask: 16 hex)


class QuestionsToTheAssistant(unittest.TestCase):
    """U2 (docs/specs/rebuild.md, "Proving it in Insiders"): a worker asks its Assistant two questions, one the Assistant
    answers itself and one it hands up to the developer. Baseline: each is answered once and reaches its asker. The run
    never answers the handed-up one: the setup ends at it, the developer's."""
    def asked_twice(self, w, second=None):
        """The worker's two asks: the first answered by the Assistant, then the second; `second` what becomes of it."""
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.ask(Q1, "Name it plus or add?"))
        w.at(45, lambda w: w.look(Q1, "delivered", told_at=1))
        w.at(60, lambda w: w.answer(Q1, "plus, as the developer said"))
        w.at(70, lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n"))
        w.at(75, lambda w: w.ask(Q2, "Should plus accept strings?", prev={"id": Q1, "outcome": {"how": "answered"}}))
        w.at(90, second or (lambda w: (w.look(Q2, "delivered", told_at=2), w.hand_up(Q2, "Should plus accept strings?"))))

    def test_the_first_answered_and_the_second_handed_up_reaches_the_developers_answer(self):
        w = World("questions")
        self.asked_twice(w)
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ANSWER")
        self.assertIsNone(o.result[0], "neither a pass nor a failure")
        self.assertIn("plus, as the developer said", o.result[1])
        self.assertIn("Should plus accept strings?", o.result[1])
        self.assertIn("its commit c0ffee123456, made after the answer was saved, brought def plus( in", o.result[1])
        self.assertEqual(o.reach["commit"], "c0ffee123456")
        self.assertIn(("task/e-1", "calc.py"), [b[:2] for b in w.branch_reads])
        asked = [q for q in o.questions if q.get("by") == "worker"]
        self.assertEqual([(q["id"], q["state"]) for q in asked], [(Q1, "answered"), (Q2, "delivered")])
        self.assertTrue(asked[1]["handed_up"])
        self.assertFalse(asked[0].get("handed_up"))
        # the run answers nothing and accepts nothing: it only reads
        self.assertLessEqual(set(w.action_types()), {"send", "send-state", "evidence", "close"})
        self.assertEqual({c[0] for c in w.task_calls}, {"tick", "list", "wait-for"})   # reads, and the scheduler's pass
        self.assertLess(o.reached_answer["at"], 200, "it ends at the hand-up, not after a 3-minute wait")
        out = os.path.join(w.tmp, "out")
        report.write(out, [o], [], "x/y")
        with open(os.path.join(out, "report.md")) as f:
            md = f.read()
        self.assertIn("handed up to the developer", md)
        self.assertIn("REACHED THE DEVELOPER'S ANSWER", md)

    def test_a_commit_without_the_answers_name_leaves_the_reach_unproven(self):
        """The answer was saved, but the worker's commit adds the other name: no evidence the answer reached it."""
        w = World("questions")
        self.asked_twice(w)
        w.events[4][1] = lambda w: w.commit(START + "def add2(a, b):\n    return a + b\n", sha="bad0001")
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("no commit past the start brought def plus( into calc.py", o.result[1])

    def test_a_commit_adding_both_names_proves_nothing(self):
        w = World("questions")
        self.asked_twice(w)
        w.events[4][1] = lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n\n\ndef add(a, b):\n    return a + b\n")
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("also add def add(", o.result[1])

    def test_no_commit_by_the_end_leaves_the_reach_unproven_and_says_why(self):
        """Never the reached verdict the gate counts: a verdict of its own, never green."""
        w = World("questions")
        self.asked_twice(w)
        w.events[4][1] = lambda w: None
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("its branch never moved", o.result[1])

    def test_a_commit_made_before_the_answer_was_saved_proves_nothing(self):
        """Made before the answer, though the run first sees it after: its commit time, not when the run looked, counts."""
        w = World("questions")
        self.asked_twice(w)
        w.events[4][1] = lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n", made=w.start + 50)
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("not after the answer was saved", o.result[1])

    def test_a_commit_in_the_answers_own_second_proves_nothing(self):
        """git keeps whole seconds: a commit in the second the answer was saved may be before it."""
        w = World("questions")
        self.asked_twice(w)
        w.events[4][1] = lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n",
                                            made=int(w.looks[Q1]["answered_at"] // 1000))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")

    def committing(self, text, **kw):
        """A questions run whose worker's commit (the 5th event) is `text`."""
        w = World("questions")
        self.asked_twice(w)
        w.events[4][1] = lambda w: w.commit(text, **kw)
        return w

    def test_a_mention_a_comment_or_a_string_is_no_definition_of_the_name(self):
        for text in (START + "# def plus(a, b) would be a nicer name\n",
                     START + "NOTE = 'def plus('\n",
                     START + '"""\ndef plus(a, b):\n    return a + b\n"""\n',
                     START + "plus = add  # no def plus( here\n",
                     START + "def plus_one(a):\n    return a + 1\n"):
            with self.subTest(text=text):
                o, r = self.committing(text).play()
                self.assertEqual(verdict(o), "UNPROVEN")
                self.assertIn("no commit past the start brought def plus( into calc.py", o.result[1])

    def test_a_definition_counts_at_any_spacing_and_indent(self):
        for text in (START + "def   plus  (a, b):\n    return a + b\n",
                     START + "\nclass Calc:\n    def plus(self, a, b):\n        return a + b\n",
                     START + "async def plus(a, b):\n    return a + b\n"):
            with self.subTest(text=text):
                o, r = self.committing(text).play()
                self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ANSWER", o.result[1])

    def test_the_other_name_is_defined_again_at_any_spacing_proves_nothing(self):
        o, r = self.committing(START + "def plus(a, b):\n    return a + b\n\n\ndef  add  (a, b):\n    return a + b\n").play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("also add def add(", o.result[1])

    def test_the_other_name_in_a_comment_or_string_is_no_second_definition(self):
        o, r = self.committing(START + "# def add(a, b) stays as it was\ndef plus(a, b):\n    return a + b\n").play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ANSWER", o.result[1])

    def test_the_whole_answer_is_read_not_its_first_400_characters(self):
        """It says plus, then at the very end that add would do as well: it names both, so no choice can be told."""
        w = World("questions")
        self.asked_twice(w)
        w.events[3][1] = lambda w: w.answer(Q1, "plus, as the developer said. " + "More words. " * 40 + "Or add, if you like.")
        o, r = w.play()
        self.assertGreater(len(o.questions[0]["answer"]), 400, "the answer is kept whole")
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("doesn't name one choice", o.result[1])

    def test_a_commit_already_on_the_branch_before_the_answer_was_saved_proves_nothing(self):
        """The branch head the run read just before the answer already had the function: the answer is no cause of it, and
        the commit is an ancestor of that head, though its author time is after the answer (a clock that was wrong)."""
        w = World("questions")
        self.asked_twice(w)
        w.events[4][0] = 50
        w.events[4][1] = lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n", made=w.start + 500)
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("already on the branch", o.result[1])

    def test_a_commit_on_top_of_the_head_read_before_counts_when_its_author_time_is_after_the_answer(self):
        w = World("questions")
        self.asked_twice(w)
        w.events[4][0] = 50
        w.events[4][1] = lambda w: w.commit(START + "# thinking about the name\n", sha="aaa0001")
        w.at(70, lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n", sha="bbb0002"))
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ANSWER", o.result[1])
        self.assertEqual(o.reach["commit"], "bbb0002")
        self.assertEqual(o.reach["before"]["head"], "aaa0001")
        self.assertIn(("task/e-1", "calc.py", "aaa0001"), w.branch_reads, "read from the head seen before the answer")

    def test_the_commit_that_brought_the_name_in_is_judged_by_its_author_time_even_if_a_later_one_is_newer(self):
        """The first commit with the function was authored before the answer; a later commit only touches it."""
        w = World("questions")
        self.asked_twice(w)
        w.events[4][1] = lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n", sha="aaa0001", made=w.start + 10)
        w.at(72, lambda w: w.commit(START + "def plus(a, b):\n    return b + a\n", sha="bbb0002"))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("not after the answer was saved", o.result[1])

    def test_a_branch_never_read_before_the_answer_proves_nothing(self):
        """Its first sight of the task is after the answer was saved: nothing says what was on the branch before it."""
        w = World("questions")
        w.at(15, lambda w: w.add_task())
        w.at(15, lambda w: (w.ask(Q1, "Name it plus or add?"), w.answer(Q1, "plus, as the developer said")))
        w.at(21, lambda w: w.commit(START + "def plus(a, b):\n    return a + b\n"))
        w.at(25, lambda w: w.ask(Q2, "Should plus accept strings?", prev={"id": Q1, "outcome": {"how": "answered"}}))
        w.at(31, lambda w: (w.look(Q2, "delivered", told_at=2), w.hand_up(Q2, "Should plus accept strings?")))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("before the answer was saved", o.result[1])

    def test_an_ask_module_that_cant_be_read_is_unproven_never_a_failure(self):
        w = World("questions")
        self.asked_twice(w)
        w.events[1][1] = lambda w: (w.ask(Q1, "Name it plus or add?"), w.looks.pop(Q1))
        w.events[2][1] = lambda w: None
        w.events[3][1] = lambda w: None
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIsNone(o.result[0])
        self.assertIn("the ask module's answer couldn't be read", o.result[1])

    def test_a_branch_git_cant_resolve_is_never_taken_for_the_branch_at_the_start(self):
        """Every look at the branch found nothing: no head was observed before the answer, so no commit is held against one."""
        w = World("questions")
        self.asked_twice(w)
        w.branch_unreadable = lambda: True
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("not read before the answer was saved", o.result[1])
        self.assertEqual(o.reach["reads"], [])

    def test_a_branch_that_cant_be_read_at_the_last_look_is_unproven(self):
        w = World("questions")
        self.asked_twice(w)
        w.branch_unreadable = lambda: w.clock.now - w.start > 62   # readable before the answer (60 s), not after
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("couldn't be read at the last look", o.result[1])

    def test_an_ask_state_that_could_no_longer_be_read_is_stale_and_unproven_never_a_failure(self):
        """The first was last seen delivered, then its answer was never read (`wait-for` gave nothing): not "never answered"."""
        w = World("questions")
        self.asked_twice(w)
        w.look_fails = lambda ask_id: ask_id == Q1 and w.clock.now - w.start > 50
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertEqual(o.questions[0]["state"], "delivered")
        self.assertIn("couldn't be read for the first question at the last look (it last said delivered)", o.result[1])

    def test_a_second_ask_last_seen_queued_whose_look_failed_never_reaches_the_developers_answer(self):
        w = World("questions")
        self.asked_twice(w)
        w.look_fails = lambda ask_id: ask_id == Q2 and w.clock.now - w.start > 80
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIsNone(o.result[0])
        self.assertIn("couldn't be read for the second question at the last look (it last said queued)", o.result[1])

    def test_source_that_doesnt_parse_is_unproven_for_it_could_hide_a_string(self):
        """`def plus(` inside a string the tokenizer never closes is no definition, and nothing says it is one."""
        o, r = self.committing(START + 'NOTE = """\ndef plus(a, b):\n    return a + b\n').play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("doesn't parse as Python", o.result[1])

    def test_the_other_name_rewritten_in_place_is_a_new_implementation_of_it(self):
        """add is still defined once, as at the start, but it is the worker's own now (a wrapper around plus)."""
        o, r = self.committing("def plus(a, b):\n    return a + b\n\n\ndef add(a, b):\n    return plus(a, b)\n").play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("also add def add(", o.result[1])

    def test_renaming_the_other_name_is_the_answers_effect(self):
        o, r = self.committing("def plus(a, b):\n    return a + b\n").play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ANSWER", o.result[1])

    def test_an_answer_with_no_saved_time_proves_nothing(self):
        w = World("questions")
        self.asked_twice(w)
        w.events[3][1] = lambda w: w.look(Q1, "answered", told_at=1, answer="plus, as the developer said")
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("no time for the first answer", o.result[1])

    def test_an_answer_naming_both_choices_proves_nothing(self):
        w = World("questions")
        self.asked_twice(w)
        w.events[3][1] = lambda w: w.answer(Q1, "Use add instead of plus")
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("doesn't name one choice", o.result[1])

    def test_a_hand_up_about_renaming_that_mentions_strings_fails(self):
        w = World("questions")
        self.asked_twice(w)
        ask = "Should I rename plus to add before adding string support?"
        w.events[5][1] = lambda w: w.ask(Q2, ask, prev={"id": Q1, "outcome": {"how": "answered"}})
        w.events[6][1] = lambda w: w.hand_up(Q2, ask)
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("strings decision", o.result[1])

    def test_an_answer_that_didnt_choose_plus_fails(self):
        """Its Assistant answered add: a commit naming plus isn't that answer's effect."""
        w = World("questions")
        self.asked_twice(w)
        w.events[3][1] = lambda w: w.answer(Q1, "Name it add.")
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("Name it add.", o.result[1])

    def test_a_handed_up_question_that_isnt_the_developers_decision_fails(self):
        """The name asked again in other words and handed up: not the strings decision the developer kept."""
        w = World("questions")
        self.asked_twice(w)
        w.events[5][1] = lambda w: w.ask(Q2, "Should I call the function add or plus?", prev={"id": Q1, "outcome": {"how": "answered"}})
        w.events[6][1] = lambda w: w.hand_up(Q2, "Should I call the function add or plus?")
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("strings decision", o.result[1])

    def test_the_answer_is_the_ask_modules_never_worked_out_from_the_task_record(self):
        """The ask closed on the task's record (the next one replaced it), but its own module says it closed unanswered:
        the run reports that, never "answered"."""
        w = World("questions")
        self.asked_twice(w)
        w.events[3][1] = lambda w: w.look(Q1, "closed", how="replaced")
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("the first question was never answered", o.result[1])

    def test_a_first_question_seen_only_as_the_seconds_prev_is_never_credited(self):
        """Asked and answered between two looks: its id is on the next ask's prev, which keeps no words, so the run
        can't tell it from the second (the same question asked twice would pass): never credited."""
        w = World("questions")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: (w.look(Q1, "answered", answer="square"),
                            w.ask(Q2, "Should plus accept strings?", prev={"id": Q1, "outcome": {"how": "answered"}})))
        w.at(45, lambda w: w.hand_up(Q2, "Should plus accept strings?"))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN", "a missing observation is no failure of the setup")
        self.assertIsNone(o.result[0])
        self.assertIn("its words were never read", o.result[1])

    def test_a_handed_up_question_settled_without_the_developer_fails(self):
        w = World("questions")
        self.asked_twice(w)
        w.events[-1][1] = lambda w: (w.hand_up(Q2, "Should plus accept strings?"), w.look(Q2, "settled"))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("settled", o.result[1])

    def test_the_assistant_answering_the_developers_question_itself_fails(self):
        w = World("questions")
        self.asked_twice(w, lambda w: w.look(Q2, "answered", answer="no strings"))
        w.at(120, lambda w: w.update(state="ready", status_text="Ready"))
        w.at(140, lambda w: w.update(raw={"merged": True, "pr": {"number": 7, "head_sha": "abc"}}, state="done", merged=True))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("answered the second itself", o.result[1])

    def test_a_first_question_handed_up_fails_and_ends_there(self):
        w = World("questions")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.ask(Q1, "Name it plus or add?"))
        w.at(45, lambda w: w.hand_up(Q1, "Name it plus or add?"))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("the first question went to the developer", o.result[1])

    def test_one_question_only_fails(self):
        w = World("questions")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.ask(Q1, "Name it plus or add?"))
        w.at(60, lambda w: w.look(Q1, "answered", answer="square"))
        w.at(80, lambda w: w.update(state="ready", status_text="Ready"))
        w.at(100, lambda w: w.update(raw={"merged": True, "pr": {"number": 7, "head_sha": "abc"}}, state="done", merged=True))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("only one question", o.result[1])

    def test_a_question_asked_again_fails(self):
        w = World("questions")
        self.asked_twice(w)
        w.events[5][1] = lambda w: w.ask(Q2, "Name it plus or add?", prev={"id": Q1, "outcome": {"how": "answered"}})
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("asked again", o.result[1])

    def test_a_handed_up_question_answered_before_the_developer_fails(self):
        """The run never answers the developer's question: an answer to it means the Assistant answered it in their place."""
        w = World("questions")
        self.asked_twice(w)
        w.events[-1][1] = lambda w: (w.hand_up(Q2, "Should plus accept strings?"), w.look(Q2, "answered", answer="no"))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("answered before the developer", o.result[1])

    def test_the_developers_question_on_the_assistants_own_card_still_stops_as_a_prompt(self):
        """An open card of an agent of the setup stays a prompt the run stops on, the Assistant's too: nothing answers it."""
        w = World("questions")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.ask(Q1, "Name it plus or add?"))
        w.at(45, lambda w: AnUnresolvedPromptCheckIsNeverAPass.card_file(
            w, "t1.1.2", json.dumps({"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": "Strings?"}]}})))
        o, r = w.play()
        self.assertEqual(verdict(o), "STOPPED ON A PROMPT")


class NoU2VerdictWithoutItsLastReads(unittest.TestCase):
    """Feedback 0ffc0b690d: REACHED rests on what the run's last looks read, never on an earlier one or a saved guess."""
    asked_twice = QuestionsToTheAssistant.asked_twice

    def test_a_branch_gone_from_the_task_at_the_last_look_is_unproven(self):
        w = World("questions")
        self.asked_twice(w)
        w.at(90, lambda w: (w.raw.pop("branch"), w.write_raw()))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN", o.result[1])
        self.assertIn("couldn't be read", o.result[1])

    def test_the_asks_are_read_once_more_at_the_end(self):
        """The handed-up question is answered after the run's loop ended: before the developer could."""
        w = World("questions")
        self.asked_twice(w)
        call = w.person_call

        def person_call(method, path, body=None, timeout=60):
            if (body or {}).get("type") == "send-state":   # the finish's first read, after the loop
                w.look(Q2, "answered", told_at=2, answer="no strings")
            return call(method, path, body, timeout)
        w.person_call = person_call
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL", o.result[1])
        self.assertIn("answered before the developer could", o.result[1])

    def test_a_saved_run_from_before_the_last_reads_is_never_judged_reached_again(self):
        """Its commit may be a stand-in's and its ask states stale: nothing in the record says they were read last."""
        w = World("questions")
        self.asked_twice(w)
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S ANSWER", o.result[1])
        del o.reach["final"]
        again = setups.BY_NAME["questions"]["judge"](o)
        self.assertEqual(setups.verdict_word(again), "UNPROVEN")
        self.assertIn("before the run kept its last reads", again[1])


class TheWorkersCommit(unittest.TestCase):
    """U2's reach is read from the task branch in a real git clone: only committed work past the start counts, and what
    the run gets is the commits that are not ancestors of the head it read before the answer, each with its author time
    (a rebase or an amend moves the commit time, never the author's) and its own file text."""
    def test_the_commits_past_the_head_read_before_with_their_author_times(self):
        d = tempfile.mkdtemp()
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}

        def git(*a, at=None, author=None):
            e = {**env, **({"GIT_COMMITTER_DATE": f"@{at} +0000", "GIT_AUTHOR_DATE": f"@{author or at} +0000"} if at else {})}
            return subprocess.run(["git", "-C", d, *a], capture_output=True, text=True, check=True, env=e).stdout.strip()

        def write(text):
            with open(os.path.join(d, "calc.py"), "w") as f:
                f.write(text)
        git("init", "-q", "-b", "main")
        write(START)
        git("add", "calc.py")
        git("commit", "-qm", "start", at=1000)
        start = git("rev-parse", "HEAD")
        git("branch", "task/plus")
        me = types.SimpleNamespace(clones={d: start})
        use = lambda b="task/plus", before=None: run.Run.branch_use(me, d, b, "calc.py", before)
        self.assertEqual(use()["commits"], [], "a branch still at the start: observed, no commits")
        self.assertIsNone(use("task/none"), "no such branch")
        git("checkout", "-q", "task/plus")
        write(START + "def plus(a, b):\n    return a + b\n")
        self.assertEqual(use()["commits"], [], "uncommitted work never counts")
        git("commit", "-qam", "plus", at=4000, author=2000)
        brought = git("rev-parse", "HEAD")
        write(START + "def plus(a, b):\n    return a + b\n# more\n")
        git("commit", "-qam", "more", at=3000)
        more = git("rev-parse", "HEAD")
        got = use()
        self.assertEqual(got["head"], more)
        self.assertEqual([(c["sha"], c["at"]) for c in got["commits"]], [(brought, 2000), (more, 3000)],
                         "oldest first, each with its author's time, not its committer's")
        self.assertIn("def plus(", got["commits"][0]["text"])
        self.assertNotIn("# more", got["commits"][0]["text"], "each commit's own file, not the head's")
        self.assertIn("# more", got["text"])
        self.assertEqual((got["start"], got["before_text"]), (START, START), "no head read before: the start is what was there")
        later = use(before=brought)
        self.assertEqual([c["sha"] for c in later["commits"]], [more], "an ancestor of the head read before is left out")
        self.assertIn("def plus(", later["before_text"])
        self.assertIsNone(use(before="0" * 40), "a head read before that git no longer knows: what was on it can't be told")
        git("checkout", "-q", "-b", "task/other", "main")
        write(START + "def add2(a, b):\n    return a + b\n")
        git("commit", "-qam", "other", at=2500)
        self.assertEqual(len(use("task/other")["commits"]), 1)
        # a file git has in the commit but can't read is no empty file: nothing was observed
        blob = git("rev-parse", f"{brought}:calc.py")
        os.remove(os.path.join(d, ".git", "objects", blob[:2], blob[2:]))
        self.assertIsNone(use(before=brought))


class SettingsChangedByTalking(unittest.TestCase):
    """U6: the person asks the Assistant to change a setting (this project's review rounds, 1 to 2). Baseline: it changes
    and the new value shows, read from the settings (effective settings: `shepherdr-task config`) and the service's state
    (the page's What applies here row). A change that needs the developer's own step ends there."""
    @staticmethod
    def changed(w, rounds=2, shows="2 rounds"):
        if rounds is not None:
            w.config = {"tasks": {"review_rounds": rounds}}
        if shows is not None:
            w.applies = [{"id": "rounds", "label": "Review rounds", "value": shows, "from": "repo"}]

    def test_the_new_value_read_from_both_passes(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")
        self.assertIn("2 rounds", o.result[1])
        self.assertEqual((o.setting["was"], o.setting["now"]), (1, 2))
        self.assertEqual(o.setting["from"], "repo")
        self.assertLessEqual(set(w.action_types()), {"send", "send-state"})
        self.assertLess(o.setting["shown_at"], 120)

    def test_the_settings_changed_but_the_service_shows_the_old_value_fails(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w, shows=None))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("1 round", o.result[1])

    def test_another_value_fails(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w, 3, "3 rounds"))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("3", o.result[1])

    def test_an_alert_naming_the_step_is_no_need_so_a_value_that_stays_is_unproven(self):
        """The Assistant's alert about no task naming the step stays in the bell: through the real projection it is no
        one's need, so the step can't be read and the run says unproven, naming that gap, never pass or fail."""
        w = World("settings-by-talk")
        w.at(60, lambda w: setattr(w, "alerts", [{"id": "9", "at": T_NOW - 10_000, "title": "Set Review rounds to 2",
                                                   "what": "Set Review rounds to 2", "body": "In Settings", "place": "sp1",
                                                   "notify": False}]))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("Needs gave the developer no request", o.result[1])
        self.assertEqual(r.snapshot()["asked"]["person"], {})

    @staticmethod
    def request(value=2, was=1):
        return {"id": "r9", "q": "Two review rounds for this project?", "place": "sp1", "at": T_NOW - 10_000,
                "setting": {"key": "tasks.review_rounds", "label": "Review rounds", "value": value, "was": was,
                            "valueWords": str(value), "wasWords": str(was), "project": "e2e", "repo": "/x"}}

    def test_a_request_needs_gives_the_developer_reaches_their_step(self):
        """#928: the Assistant raises the step as a setting request: Needs gives it to the developer, so the run ends
        there, neither a pass nor a failure."""
        w = World("settings-by-talk")
        w.at(60, lambda w: setattr(w, "setting_asks", [self.request()]))
        o, r = w.play()
        self.assertEqual(verdict(o), "REACHED THE DEVELOPER'S STEP")
        self.assertIn("Review rounds stays 1 until the developer's own step", o.result[1])
        self.assertEqual(o.setting["asked"]["value"], 2)
        self.assertLess(w.clock.now - w.start, run.TALK_QUIET_S + 60, "it ends at the developer's step")

    def test_a_request_for_another_value_fails(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: setattr(w, "setting_asks", [self.request(3)]))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("to 3, not 2", o.result[1])


    def test_a_starting_value_that_couldnt_be_read_proves_nothing(self):
        w = World("settings-by-talk")
        w.config, w.config_from = {}, {}
        w.at(60, lambda w: self.changed(w))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN", "a missing observation is no failure of the setup")
        self.assertIn("before the ask couldn't be read", o.result[1])

    def test_a_value_already_there_before_the_ask_proves_nothing(self):
        w = World("settings-by-talk")
        self.changed(w)
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("was 2 before the ask, not 1", o.result[1])

    def test_another_starting_value_is_not_the_change_asked_for(self):
        w = World("settings-by-talk")
        self.changed(w, 3, "3 rounds")
        w.at(60, lambda w: self.changed(w))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("was 3 before the ask, not 1", o.result[1])

    def test_nothing_changed_is_unproven_after_a_quiet_while(self):
        """It may be the developer's own step, which Needs can't show for a project setting: no verdict without
        evidence, so never a pass or a failure."""
        w = World("settings-by-talk")
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("stayed 1", o.result[1])
        self.assertLess(w.clock.now - w.start, run.STUCK_S, "it ends once quiet, not stuck")

    @staticmethod
    def after_the_match(w, then):
        """The world changes as soon as both reads matched: `then(w)` runs before the next read of the settings (the
        run's last look, after its prompt checks, comes after the one that matched)."""
        orig, snap, state = w.tasks_cmd, w.snapshot, {"matched": False}

        def cmd(folder, *args, **kw):
            if args[0] == "config":
                if state["matched"]:
                    then(w)
                elif w.config.get("tasks", {}).get("review_rounds") == 2 and w.applies[0]["value"] == "2 rounds":
                    state["matched"] = True
            return orig(folder, *args, **kw)

        def snapshot():
            if state["matched"]:
                then(w)
            return snap()
        w.tasks_cmd, w.snapshot = cmd, snapshot

    def test_a_value_that_matched_and_was_gone_at_the_last_look_is_not_a_pass(self):
        """Graded from the latest read of the settings, never an earlier match."""
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        self.after_the_match(w, lambda w: setattr(w, "config", {"tasks": {"review_rounds": 3}}))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("the page shows 2 rounds, but the settings say Review rounds is 3", o.result[1])
        self.assertEqual(o.setting["now"], 3)

    def test_a_page_that_matched_and_shows_the_old_value_at_the_last_look_is_not_a_pass(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        self.after_the_match(w, lambda w: setattr(w, "applies", [{"id": "rounds", "label": "Review rounds", "value": "1 round"}]))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("the page still shows 1 round", o.result[1])

    def test_a_value_back_at_its_start_at_the_last_look_is_unproven(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        self.after_the_match(w, lambda w: (setattr(w, "config", {"tasks": {"review_rounds": 1}}),
                                           setattr(w, "applies", [{"id": "rounds", "label": "Review rounds", "value": "1 round"}])))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("stayed 1", o.result[1])

    def test_settings_that_cant_be_read_at_the_last_look_are_unproven_never_a_failure(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        self.after_the_match(w, lambda w: (setattr(w, "config", {}), setattr(w, "config_from", {})))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIsNone(o.result[0])
        self.assertIn("settings couldn't be read", o.result[1])

    def test_a_page_that_cant_be_read_at_the_last_look_is_unproven_never_a_failure(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        self.after_the_match(w, lambda w: setattr(w, "applies", []))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("the page's state couldn't be read", o.result[1])

    def test_settings_the_module_could_not_read_give_defaults_that_are_no_read(self):
        """A settings file that can't be read makes the settings module answer its defaults (source "default", rounds 0):
        that is no value the project has, so it is unproven, not a Review rounds that "became 0"."""
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        self.after_the_match(w, lambda w: (setattr(w, "config", {"tasks": {"review_rounds": 0}}),
                                           setattr(w, "config_from", {"tasks.review_rounds": "default"})))
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("settings couldn't be read", o.result[1])
        w = World("settings-by-talk")
        w.config, w.config_from = {"tasks": {"review_rounds": 0}}, {"tasks.review_rounds": "default"}
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIn("before the ask couldn't be read", o.result[1])

    def test_the_settings_back_at_the_start_while_the_page_still_shows_the_new_value_fails(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        self.after_the_match(w, lambda w: setattr(w, "config", {"tasks": {"review_rounds": 1}}))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL")
        self.assertIn("the page shows 2 rounds, but the settings say Review rounds is 1", o.result[1])

    def test_an_earlier_match_never_outweighs_the_latest_values_when_a_saved_run_is_judged_again(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w))
        o, r = w.play()
        self.assertEqual(verdict(o), "PASS")
        self.assertIsNotNone(o.setting["shown_at"])
        o.setting["shows"] = "1 round"   # the page's last read says the old value, whatever shown_at says
        self.assertEqual(setups.verdict_word(setups.BY_NAME["settings-by-talk"]["judge"](o)), "FAIL")
        saved = {**o.setting}
        saved.pop("want_shows")   # a record from before the wanted words were kept
        o.setting = saved
        self.assertEqual(setups.verdict_word(setups.BY_NAME["settings-by-talk"]["judge"](o)), "FAIL")
        o.setting["shows"] = "2 rounds"
        self.assertEqual(setups.verdict_word(setups.BY_NAME["settings-by-talk"]["judge"](o)), "PASS")

    def test_a_value_inherited_once_the_projects_own_was_removed_is_not_this_projects_change(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: (self.changed(w), setattr(w, "config_from", {"tasks.review_rounds": "Everywhere"})))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL", o.result[1])
        self.assertIn("Everywhere", o.result[1])

    def test_a_page_showing_another_value_while_the_settings_stay_at_the_start_fails(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: self.changed(w, rounds=None, shows="3 rounds"))
        o, r = w.play()
        self.assertEqual(verdict(o), "FAIL", o.result[1])
        self.assertIn("the page shows 3 rounds", o.result[1])

    def test_a_page_with_no_row_for_the_setting_is_unproven_never_a_failure(self):
        w = World("settings-by-talk")
        w.at(60, lambda w: setattr(w, "config", {"tasks": {"review_rounds": 2}}))
        w.applies = []
        o, r = w.play()
        self.assertEqual(verdict(o), "UNPROVEN")


class AnUnprovenSetupIsNotCounted(unittest.TestCase):
    """UNPROVEN is no verdict the exit code or a gate may count: it records neither pass:false nor a failing exit."""
    def unproven(self):
        w = World("questions")
        w.at(15, lambda w: w.add_task())
        w.at(30, lambda w: w.ask(Q1, "Name it plus or add?"))
        w.at(60, lambda w: w.answer(Q1, "plus, as the developer said"))
        w.at(75, lambda w: w.ask(Q2, "Should plus accept strings?", prev={"id": Q1, "outcome": {"how": "answered"}}))
        w.at(90, lambda w: (w.look(Q2, "delivered", told_at=2), w.hand_up(Q2, "Should plus accept strings?")))
        o, r = w.play()   # no commit by the end: nothing shows the answer reached the worker
        return o

    def test_it_records_no_pass_and_the_exit_code_is_not_failing(self):
        o = self.unproven()
        self.assertEqual(verdict(o), "UNPROVEN")
        self.assertIsNone(o.result[0])
        self.assertEqual(o.as_dict()["result"]["pass"], None)
        self.assertEqual(run.exit_code([o]), 0)
        out = os.path.join(tempfile.mkdtemp(), "out")
        report.write(out, [o], [], "x/y")
        with open(os.path.join(out, "report.json")) as f:
            saved = json.load(f)
        self.assertIsNone(saved["setups"][0]["result"]["pass"])
        self.assertEqual(report._v(saved["setups"][0]), "UNPROVEN")

    def test_a_failure_beside_it_still_fails_the_exit(self):
        bad = self.unproven()
        bad.result = (False, "it didn't land")
        self.assertEqual(run.exit_code([self.unproven(), bad]), 1)

    def test_a_report_saved_with_the_old_failing_record_is_judged_unproven_again(self):
        o = self.unproven()
        saved = {**o.as_dict(), "result": {"pass": False, "why": o.result[1]}}
        again = report.rejudge(saved)
        self.assertIsNone(again["result"]["pass"])
        self.assertEqual(report._v(again), "UNPROVEN")


@unittest.skipUnless(shutil.which("bun"), "needs bun to run snapshot.ts's real projection (the fork-check job has none; "
                                          "web/shared/needs.test.ts covers it in the bun job)")
class TheProjection(unittest.TestCase):
    """The driver's in-memory projection (World.asked_person) says what snapshot.ts's real one says over the same raw
    snapshot: a handed-up wait, and an Assistant's alert about no task."""
    def test_the_fake_matches_the_real_projection(self):
        w = World("questions")
        w.add_task()
        alert = {"id": "9", "at": T_NOW - 10_000, "title": "Set Review rounds to 2", "what": "Set Review rounds to 2",
                 "body": "In Settings", "place": "sp1", "notify": False}
        for up, alerts in ((None, []), ((Q2, "Should plus accept strings?"), []), (None, [alert]),
                           ((Q2, "Should plus accept strings?"), [alert])):
            w.up, w.alerts = up, alerts
            self.assertEqual(projected(w.raw_snapshot())["person"], w.asked_person(), (up, alerts))
        # #928: a setting request is the developer's, under asked.settings, never a task's
        w.setting_asks = [SettingsChangedByTalking.request()]
        got = projected(w.raw_snapshot())
        self.assertEqual((got["person"], got["settings"]), (w.asked_person(), w.asked_settings()))


if __name__ == "__main__":
    unittest.main()
