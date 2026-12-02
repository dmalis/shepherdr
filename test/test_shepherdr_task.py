"""shepherdr-task: every module compiles, the add-on switch it reads, and (on CI only, where HOME is a throwaway) its commands start. On a person's machine shepherdr-task never runs with another HOME."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
CI = os.environ.get("CI") == "true"
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)


class ShepherdrTask(unittest.TestCase):
    def test_compiles(self):
        files = [os.path.join(BIN, "shepherdr-task")] + [os.path.join(BIN, "shepherdr_task", f) for f in sorted(os.listdir(os.path.join(BIN, "shepherdr_task"))) if f.endswith(".py")]
        files += [os.path.join(ROOT, "mods", "artifacts", "bin", "shepherdr-artifact"), os.path.join(ROOT, "bin", "shepherdr-secret"),
                  os.path.join(ROOT, "bin", "sync-shared"), os.path.join(ROOT, "bin", "shepherdr")]
        for f in files:
            with open(f, "rb") as fh:
                compile(fh.read(), f, "exec")

    def test_plugin_off(self):
        """3.2: Settings › Plugins (Everywhere's plugins_off) is what shepherdr-task obeys; 3.1's add-on list ("off") is
        ignored. Screens off: no browser for a worker (asked as "browser", its 3.1 name)."""
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"everywhere": {"plugins_off": ["screens", "schedules"], "off": ["voice", "machines"]}}, f)
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                "from shepherdr_task.base import addon_off, plugin_off;"
                "print(addon_off('browser'), plugin_off('screens'), plugin_off('schedules'), plugin_off('voice'), plugin_off('machines'), plugin_off('reactions'))")
        env = {**os.environ, "SHEPHERDR_TASK_SETTINGS": f.name}
        out = subprocess.run([sys.executable, "-c", code, BIN], capture_output=True, text=True, env=env)
        os.unlink(f.name)
        self.assertEqual(out.stdout.split(), ["True", "True", "True", "False", "False", "False"], out.stderr)

    def test_reactions_plugin_off_is_reactions_off(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import settings
        on = {"everywhere": {"agents": {"reactions": True}}, "spaces": {"sp1": {"agents": {"reactions": True}}}}
        self.assertTrue(settings.reactions_on("sp1", on))
        off = {**on, "everywhere": {**on["everywhere"], "plugins_off": ["reactions"]}}
        self.assertFalse(settings.reactions_on("sp1", off))
        self.assertFalse(settings.reactions_on(None, off))

    def test_tell_takes_a_chat_mention(self):
        """A chat's #-mention (core/mentions.js) names its Assistant for tell-assistant: whole, its target, or #name."""
        code = ("import sys, json; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                "from shepherdr_task.machines import _find;"
                "rows = [{'target': 'vm-demo/t3', 'route': 'vm-demo', 'space': 'sp-shop', 'space_name': 'shop'},"
                "        {'target': 't1', 'route': None, 'space': 'sp-web', 'space_name': 'web'}];"
                "print(json.dumps([[a['target'] for a in _find(rows, t)] for t in sys.argv[2:]]))")
        forms = ["[#shop](space:vm-demo/sp-shop)", "space:vm-demo/sp-shop", "vm-demo/sp-shop", "sp-shop", "#shop", "[#web](space:sp-web)", "#nope"]
        out = subprocess.run([sys.executable, "-c", code, BIN, *forms], capture_output=True, text=True)
        self.assertEqual(json.loads(out.stdout), [["vm-demo/t3"]] * 5 + [["t1"], []], out.stderr)

    def test_tell_always_says_whether_it_arrived(self):
        """#1079 #1141: tell-assistant never returned, and nobody knew whether it went. It ends within its wait and
        says delivered or not, and why: from Codex's sandbox, that Herdr can't be reached."""
        sys.path.insert(0, BIN)
        import argparse
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        from shepherdr_task import machines
        from shepherdr_task.base import Fail
        args = argparse.Namespace(target="t3", text="hi", json=False)
        sandbox = subprocess.CompletedProcess([], 1, "", '{"error":{"message":"cannot start core: Read-only file system (os error 30)"}}')
        with mock.patch.object(machines.subprocess, "run", return_value=sandbox), \
                mock.patch.object(machines, "tell", side_effect=AssertionError("never tried")):
            with self.assertRaises(Fail) as e:
                machines.cmd_tell(args)
        self.assertIn("Not delivered to t3: a sandbox", str(e.exception))
        ok = subprocess.CompletedProcess([], 0, "{}", "")
        with mock.patch.object(machines.subprocess, "run", return_value=ok):
            with mock.patch.object(machines, "tell", side_effect=lambda *a: time.sleep(5)), \
                    mock.patch.dict(os.environ, {"SHEPHERDR_TASK_TELL_WAIT": "1"}):
                t0 = time.time()
                with self.assertRaises(Fail) as e:
                    machines.cmd_tell(args)
                self.assertLess(time.time() - t0, 3)
            self.assertIn("Not delivered to t3: no answer from Herdr in 1 s", str(e.exception))
            with mock.patch.object(machines, "tell", side_effect=Fail("couldn't deliver to t3")):
                with self.assertRaises(Fail) as e:
                    machines.cmd_tell(args)
            self.assertEqual(str(e.exception), "Not delivered to t3: couldn't deliver to t3")
            with mock.patch.object(machines, "tell", return_value={"to": "t3", "space": "shop", "can_reply": True, "held": False}):
                out = io.StringIO()
                with redirect_stdout(out):
                    machines.cmd_tell(args)
            self.assertEqual(out.getvalue().strip(), "Delivered to t3 (shop).")

    @unittest.skipUnless(CI, "runs only on CI: shepherdr-task never runs with a changed HOME on a person's machine")
    def test_commands_start(self):
        home = tempfile.mkdtemp()
        env = {**os.environ, "HOME": home, "SHEPHERDR_TASK_STORE": os.path.join(home, "tasks")}
        for args in (["--help"], ["--version"], ["list", "--help"], ["machines", "sync", "--help"]):
            p = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), *args], capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, f"shepherdr-task {' '.join(args)}: {p.stderr}")
