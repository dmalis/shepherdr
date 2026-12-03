"""Layer 10's live proof on two throwaway herdr-core sessions (10c and 10d together; docs/specs/layers/10-authority-fan-out-and-
wakeups.md, "Part 10d", the two-core proof). Opt-in: SHEPHERDR_REAL_CORE=1 and a real hc. Core "a" links core "b" as a
machine (AGENTS.md, "A cross-machine send without ssh": `hc machine add --via 'sh -c' --name vmb --session b`), and every
step on b runs over that link (`hc exec --on vmb`), as another machine's Shepherdr reaches this one. b has its own store
and settings file with `settlement` on; a sends what a peer sends.

- A Stable peer's whole-file write fails at b's fence (`<file>.sync-tmp` a folder, as the settings keeper makes it) and
  leaves b's file and its store's copy as they were.
- A synced revocation: a's save through b's boundary (`shepherdr-task _settings-save` over the link) moves Who decides
  to the developer; b's copy follows at the next revision, and b's settle then refuses the Assistant it let before.
- Fan-out live on b: one setting news is one record to sp1's Assistant, typed once into its terminal, never into sp2's
  (sharing its folder); sent again, nothing is typed; an older revision is refused and typed nowhere.
- The same through the Assistants' settings pass itself (10d part 2), with stand-in agents (test/timing_agent.py) that
  report their status: a setting never starts a turn (kinds.json's next-turn), so while sp1's Assistant works its
  record stays owed and nothing is typed; once it rests the next pass types it once, a pass after that nothing, and
  sp2's Assistant hears nothing."""
import home_guard  # noqa: F401  (first: a throwaway HOME and runtime folder)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "test"))
from test_guard import HC, unguarded  # noqa: E402

FAR = os.path.join(ROOT, "test", "two_cores_b.py")
STAND_IN = os.path.join(ROOT, "test", "timing_agent.py")
TASK = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")


@unittest.skipUnless(HC and os.environ.get("SHEPHERDR_REAL_CORE") == "1", "a real herdr-core: SHEPHERDR_REAL_CORE=1")
class TwoCores(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        n = f"{os.getpid()}{os.urandom(3).hex()}"
        self.a, self.b = f"shep10a{n}", f"shep10b{n}"
        self.env = {"HOME": os.environ["HOME"], "PATH": unguarded(os.environ["PATH"]), "TERM": "xterm",
                    "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"]}
        for s in (self.b, self.a):   # cleanups run last first: a (and its link) stops before b, so nothing wakes b again
            self.addCleanup(self.hc, s, "server", "stop")
            self.assertEqual(self.hc(s, "server", "start").returncode, 0)
        r = self.hc(self.a, "machine", "add", "--via", "sh -c", "--name", "vmb", "--session", self.b, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        # b's own Shepherdr: its store and settings file, settlement on, saved through its boundary
        self.store, self.file = os.path.join(self.tmp, "b-store"), os.path.join(self.tmp, "b-settings.json")
        os.makedirs(self.store)
        self.far_env = {"SHEPHERDR_TASK_STORE": self.store, "SHEPHERDR_TASK_SETTINGS": self.file,
                        "SHEPHERDR_SESSION": self.b, "HC_SESSION": self.b, "PATH": self.env["PATH"],
                        "SHEPHERDR_TASK_THROWAWAY": "1"}   # shepherdr-task's own hc calls on b (the pass), in this runtime folder only
        self.first = {"everywhere": {"plugins_on": ["settlement"], "tasks": {"decides": "assistant"}}}
        got = self.save(self.first, {})
        self.assertTrue(got["ok"], got)

    def hc(self, session, *args, stdin=None):
        return subprocess.run([HC, *args], env={**self.env, "HC_SESSION": session}, input=stdin, capture_output=True,
                              text=True, timeout=90)

    def on_b(self, *argv, stdin=None):
        """argv run on b over a's link to it (hc exec --on vmb), with b's Shepherdr environment."""
        env = [f"--env={k}={v}" for k, v in self.far_env.items()]
        return self.hc(self.a, "exec", "--on", "vmb", *env, *(["--stdin"] if stdin is not None else []), "--",
                       *argv, stdin=stdin)

    def far(self, *step):
        r = self.on_b(sys.executable, FAR, *step)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def save(self, nxt, base):
        """A peer's settings sync: through b's own boundary, over the link."""
        r = self.on_b(sys.executable, TASK, "_settings-save", stdin=json.dumps({"next": nxt, "base": base, "writer": "sync"}))
        return json.loads(r.stdout.strip().splitlines()[-1])

    def read(self):
        with open(self.file) as f:
            return json.load(f)

    def test_a_stable_peers_raw_write_fails_at_the_fence(self):
        os.makedirs(f"{self.file}.sync-tmp", mode=0o700)   # the settings keeper's fence (settings-keeper.ts fenceSync)
        before, copy = self.read(), self.far("copy")
        older = {"everywhere": {"plugins_on": ["settlement"], "tasks": {"decides": "person"}}}
        r = self.on_b("sh", "-c", 'cat > "$0.sync-tmp" && mv "$0.sync-tmp" "$0"', self.file, stdin=json.dumps(older))
        self.assertNotEqual(r.returncode, 0, "the older peer's whole-file write must fail at the fence")
        self.assertEqual(self.read(), before)
        self.assertEqual(self.far("copy"), copy)

    def test_a_synced_revocation_holds_on_the_far_side_from_its_save(self):
        self.far("ask")
        base = self.read()
        revoked = json.loads(json.dumps(base))
        revoked["everywhere"]["tasks"]["decides"] = "person"
        got = self.save(revoked, base)
        self.assertTrue(got["ok"], got)
        self.assertEqual(self.far("copy")["revision"], base["revision"] + 1)
        self.assertEqual(self.far("copy")["settings"]["everywhere"]["tasks"]["decides"], "person")
        settled = self.far("settle")
        self.assertFalse(settled["ok"])
        self.assertIn("Only the developer may settle this", settled["error"])
        # given back: the Assistant settles it again from that save on
        back = self.read()
        again = json.loads(json.dumps(back))
        again["everywhere"]["tasks"]["decides"] = "assistant"
        self.assertTrue(self.save(again, back)["ok"])
        self.assertEqual(self.far("settle"), {"ok": True, "by": "assistant:sp1"})

    def test_one_setting_news_is_typed_once_into_its_own_spaces_assistant(self):
        outs = {}
        for name, space in (("as1", "sp1"), ("as2", "sp2")):   # two spaces on one folder
            outs[name] = os.path.join(self.tmp, f"{name}.out")
            r = self.hc(self.b, "run", "--bg", "--name", name, "--label", "shepherdr.role=coordinator",
                        "--label", f"shepherdr.space={space}", "--", "sh", "-c", f"cat > {outs[name]}")
            self.assertEqual(r.returncode, 0, r.stderr)
        first = self.far("fanout", "off", "5")
        self.assertEqual((first["owes"], first["typed"]), (["assistant:sp1"], ["assistant:sp1"]), first)
        self.assertEqual(self.far("fanout", "off", "5")["typed"], [], "the same again: nothing typed")
        self.assertEqual(self.far("fanout", "on", "4")["refused"], "stale", "an older revision: typed nowhere")
        time.sleep(1)
        with open(outs["as1"]) as f:
            one = f.read()
        with open(outs["as2"]) as f:
            two = f.read()
        self.assertEqual(one.count("setting review is now off (seq 5)"), 1, one)
        self.assertNotIn("seq 4", one)
        self.assertEqual(two, "", "never the other space sharing its folder")

    def stand_in(self, name, space, logs):
        """An Assistant on b: the stand-in agent (test/timing_agent.py, named claude, reporting its status as Claude
        Code does), started on a brief and held working on it while <logs>/hold exists -> its terminal id."""
        r = self.hc(self.b, "run", "--bg", "--name", name, "--label", "shepherdr.role=coordinator",
                    "--label", f"shepherdr.space={space}", "--", sys.executable, STAND_IN, logs, "Start the day")
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.term(name)

    def term(self, name):
        return json.loads(self.hc(self.b, "get", name, "--json").stdout)["address"]

    def state_of(self, name):
        st = (json.loads(self.hc(self.b, "get", name, "--json").stdout).get("status") or {})
        return st.get("state") if isinstance(st, dict) else st

    def until(self, name, states):
        for _ in range(100):
            if self.state_of(name) in states:
                return
            time.sleep(0.1)
        self.fail(f"{name} never reached {states}: {self.state_of(name)}")

    def inputs(self, logs, term):
        try:
            with open(os.path.join(logs, f"{term}.jsonl")) as f:
                return [e["text"] for e in map(json.loads, f) if e["ev"] == "input"]
        except OSError:
            return []

    def test_setting_news_through_the_pass_waits_for_its_assistants_rest_and_goes_once(self):
        """Part 1's review: the proof through settings_pass itself. The contract's next-turn rule (kinds.json: a setting
        never starts a turn): while sp1's Assistant works, the pass types nothing and its record stays owed; once it
        rests, the next pass types it once, and a pass after that nothing. sp2's Assistant, on the same folder with a
        setting of its own unchanged, is told nothing."""
        logs = os.path.join(self.tmp, "agents")
        os.makedirs(os.path.join(logs, "do"))
        open(os.path.join(logs, "hold"), "w").close()
        terms = {name: self.stand_in(name, space, logs) for name, space in (("as1", "sp1"), ("as2", "sp2"))}
        for name in terms:
            self.until(name, ("working",))
            self.assertEqual(self.far("note", terms[name]), {"note": True})
        base = self.read()
        nxt = json.loads(json.dumps(base))
        nxt.setdefault("spaces", {})["sp1"] = {"agents": {"suggestions": False}}   # a setting of the space's own
        self.assertTrue(self.save(nxt, base)["ok"])
        rev = base["revision"] + 1
        rid = f"setting:sp1:suggestions:{rev}"
        busy = self.far("pass")
        self.assertEqual(self.inputs(logs, terms["as1"]), [], "never typed into a turn")
        self.assertEqual(busy["marks"].get(rid), {"assistant:sp1": "pending"}, busy)
        for name in terms:   # both turns end: each Assistant rests
            with open(os.path.join(logs, "do", terms[name]), "a") as f:
                f.write(json.dumps({"done": True}) + "\n")
            self.until(name, ("done", "idle"))
        went = self.far("pass")
        self.assertEqual(went["marks"].get(rid), {"assistant:sp1": "typed"}, went)
        self.far("pass")
        one = self.inputs(logs, terms["as1"])
        self.assertEqual(len(one), 1, one)
        self.assertIn('name="suggestions"', one[0])
        self.assertEqual(self.inputs(logs, terms["as2"]), [], "never the other space sharing its folder")
        self.assertEqual(list(went["marks"]), [rid], "one record, to sp1's Assistant only")


if __name__ == "__main__":
    unittest.main()
