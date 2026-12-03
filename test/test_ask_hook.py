"""hooks/ask-hook.sh, the PermissionRequest hook of Claude Code and Codex (SHEP-91): every ask waits for the chat's
card, whether or not a chat shows the agent right now (a person on the web or a phone still gets it), and the terminal
stays a way to answer. Runs the real script on a throwaway app home with a fake hc; never the real data/chat-asks."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "ask-hook.sh")
REQ = {"tool_name": "Bash", "tool_input": {"command": "touch made.txt"}, "cwd": "/tmp/x", "transcript_path": ""}
ALLOW = json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}})

# hc get <t> --json: the terminal as the test's state file says (status, argv)
FAKE_HC = """#!/bin/sh
[ "$1" = get ] || exit 1
cat "$FAKE_HC_STATE"
"""


@unittest.skipUnless(shutil.which("jq"), "the hook watches the terminal with jq")
class AskHook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ask-hook-")
        self.app = os.path.join(self.tmp, "app")
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "hc"), "w") as f:
            f.write(FAKE_HC)
        os.chmod(os.path.join(self.bin, "hc"), 0o755)
        self.state = os.path.join(self.tmp, "state.json")
        self.term({"state": "live", "status": "working", "argv": ["claude"]})
        # dmalis/shepherdr#670: `date +%s` moved on by the seconds in a file (later()), so a wait of minutes or a day
        # is tried at once; every other date as it is
        self.shift = os.path.join(self.tmp, "shift")
        with open(os.path.join(self.bin, "date"), "w") as f:
            f.write(f'#!/bin/sh\nif [ "$1" = +%s ]; then echo $(( $({shutil.which("date")} +%s) + $(cat {self.shift} 2>/dev/null || echo 0) ))\n'
                    f'else exec {shutil.which("date")} "$@"; fi\n')
        os.chmod(os.path.join(self.bin, "date"), 0o755)
        self.asks = os.path.join(self.app, "data", "chat-asks")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def later(self, seconds):
        with open(self.shift, "w") as f:
            f.write(str(seconds))

    def ended(self, ask):
        with open(os.path.join(self.asks, "end", ask)) as f:
            return f.read().strip()

    def term(self, t):
        with open(self.state + ".tmp", "w") as f:
            json.dump(t, f)
        os.replace(self.state + ".tmp", self.state)

    def start(self, req=None, **env):
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": self.tmp, "HERDR_APP_HOME": self.app,
             "HC_TERMINAL_ID": "t9", "FAKE_HC_STATE": self.state, **env}
        p = subprocess.Popen(["sh", HOOK], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=e)
        p.stdin.write(json.dumps(req or REQ).encode())
        p.stdin.close()
        return p

    @staticmethod
    def out(p, timeout=10):
        p.wait(timeout=timeout)
        with p.stdout:
            return p.stdout.read()

    def waiting(self, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            d = os.path.join(self.asks, "req")
            got = [n for n in os.listdir(d) if n.endswith(".json")] if os.path.isdir(d) else []
            if got:
                return got[0][:-5]
            time.sleep(0.05)
        return None

    def test_asks_the_chat_with_no_chat_showing_the_agent(self):
        # no data/chat-asks/open/<terminal>: before SHEP-91 it left this to the terminal at once
        p = self.start()
        ask = self.waiting()
        self.assertIsNotNone(ask, "the request waits for a card")
        self.assertTrue(ask.startswith("t9."))
        with open(os.path.join(self.asks, "ans", ask + ".json"), "w") as f:
            f.write(ALLOW)
        out = self.out(p)
        self.assertEqual(json.loads(out), json.loads(ALLOW))
        self.assertFalse(os.path.exists(os.path.join(self.asks, "req", ask + ".json")), "the card closes")

    def test_an_answer_written_to_the_cli_leaves_its_receipt(self):
        # dmalis/shepherdr#670's review: the app counts an answer as delivered only on this receipt (service/asks.ts
        # taken), which the hook writes once the answer went out to the CLI, holding that very answer
        p = self.start()
        ask = self.waiting()
        a = os.path.join(self.asks, "ans", ask + ".json")
        with open(a, "w") as f:
            f.write(ALLOW)
        self.assertEqual(json.loads(self.out(p)), json.loads(ALLOW))
        with open(a + ".sent") as f:
            self.assertEqual(f.read(), ALLOW)
        self.assertFalse(os.path.exists(a) or os.path.exists(a + ".got"))

    def test_answered_in_the_terminal_closes_the_card(self):
        p = self.start()
        ask = self.waiting()
        self.term({"state": "live", "status": "blocked", "argv": ["claude"]})
        time.sleep(0.8)
        self.term({"state": "live", "status": "working", "argv": ["claude"]})
        out = self.out(p)
        self.assertEqual(out, b"", "no decision from the hook: the terminal's answer stands")
        with open(os.path.join(self.asks, "end", ask)) as f:
            self.assertEqual(f.read().strip(), "Answered in the terminal")

    def test_answer_in_terminal_from_the_card(self):
        p = self.start()
        ask = self.waiting()
        open(os.path.join(self.asks, "ans", ask + ".json"), "w").close()
        out = self.out(p)
        self.assertEqual(out, b"")

    # dmalis/shepherdr#847: a Claude in Full access asks only its questions, through a PreToolUse hook (a PermissionRequest
    # hook would switch off the developer's CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS): the same card, its
    # answer given back in PreToolUse's words, as Claude Code's docs say a question tool's hook answers
    QUESTION = {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion", "cwd": "/tmp/x", "transcript_path": "",
                "tool_input": {"questions": [{"question": "Which one?", "header": "Pick", "multiSelect": False,
                                              "options": [{"label": "A", "description": "a"}, {"label": "B", "description": "b"}]}]}}

    def question_answered(self, answer, env=None):
        p = self.start(self.QUESTION, **(env or {}))
        ask = self.waiting()
        self.assertIsNotNone(ask, "the question waits for its card")
        with open(os.path.join(self.asks, "req", ask + ".json")) as f:
            self.assertEqual(json.load(f), self.QUESTION, "the card reads the request as it came")
        a = os.path.join(self.asks, "ans", ask + ".json")
        with open(a, "w") as f:
            f.write(answer)
        out = self.out(p)
        self.assertTrue(os.path.exists(a + ".sent"), "its receipt: delivered")
        return json.loads(out) if out.strip() else None

    def test_a_full_access_question_gets_the_cards_answer_as_pretooluse_words(self):
        picked = {**self.QUESTION["tool_input"], "answers": {"Which one?": "B"}}
        answer = json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                                    "decision": {"behavior": "allow", "updatedInput": picked}}})
        self.assertEqual(self.question_answered(answer), {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": picked}})
        deny = json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                                  "decision": {"behavior": "deny", "message": "Talk it over first."}}})
        self.assertEqual(self.question_answered(deny), {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "Talk it over first."}})
        # Answer in terminal: no decision, so Claude asks in its terminal
        self.assertIsNone(self.question_answered(""))

    def test_a_full_access_question_is_never_taken_as_answered_in_the_terminal(self):
        # Claude shows no prompt of its own while a PreToolUse hook runs: its status moving is no answer
        p = self.start(self.QUESTION)
        ask = self.waiting()
        self.term({"state": "live", "status": "blocked", "argv": ["claude"]})
        time.sleep(0.8)
        self.term({"state": "live", "status": "working", "argv": ["claude"]})
        time.sleep(0.8)
        self.assertIsNone(p.poll(), "still waiting for the card")
        self.assertTrue(os.path.exists(os.path.join(self.asks, "req", ask + ".json")))
        picked = {**self.QUESTION["tool_input"], "answers": {"Which one?": "A"}}
        with open(os.path.join(self.asks, "ans", ask + ".json"), "w") as f:
            json.dump({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow", "updatedInput": picked}}}, f)
        self.assertEqual(json.loads(self.out(p))["hookSpecificOutput"]["updatedInput"], picked)

    def test_a_full_access_question_without_jq(self):
        # where jq is missing (no hc either: only while a chat shows the agent), python3 gives the same words
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        for tool in ("sh", "cat", "mv", "rm", "mkdir", "find", "grep", "stat", "sleep", "python3", "tr", "sed", "cut",
                     "ps", "dirname", "printf", "touch"):
            # the system's own, never a wrapper earlier on PATH (an agent's guard)
            found = next((x for x in (f"/usr/bin/{tool}", f"/bin/{tool}") if os.path.exists(x)), None)
            if found:
                os.symlink(found, os.path.join(bare, tool))
        os.symlink(os.path.join(self.bin, "date"), os.path.join(bare, "date"))
        os.makedirs(os.path.join(self.asks, "open"))
        open(os.path.join(self.asks, "open", "t9"), "w").close()
        picked = {**self.QUESTION["tool_input"], "answers": {"Which one?": "B"}}
        answer = json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                                    "decision": {"behavior": "allow", "updatedInput": picked}}})
        self.assertEqual(self.question_answered(answer, {"PATH": bare}), {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": picked}})

    def test_a_task_workers_codex_hands_it_over_through_its_own_hook(self):
        # Codex runs ~/.codex/hooks.json's copy beside the worker's `shepherdr-task _allow` and waits for both: this copy
        # steps aside, and the one _allow runs (SHEPHERDR_ASK_CHAINED) asks the card
        # its real argv (#866: the hook is inside a -c value, never a word of its own, and both put up a card)
        sys_path = os.path.join(ROOT, "mods", "tasks", "bin")
        code = f"import sys; sys.path.insert(0, {sys_path!r}); from shepherdr_task.launch import own_argv; import json; print(json.dumps(own_argv(['codex', 'go'])))"
        argv = json.loads(subprocess.run(["python3", "-c", code], capture_output=True, text=True, check=True).stdout)
        self.assertNotIn("_allow", argv)
        self.term({"state": "live", "status": "working", "argv": ["sh", "-c", "x", *argv]})
        out = self.out(self.start())
        self.assertEqual(out, b"")
        self.assertIsNone(self.waiting(0.2))
        p = self.start(SHEPHERDR_ASK_CHAINED="1")
        self.assertIsNotNone(self.waiting())
        p.kill()
        p.wait()
        p.stdout.close()

    def test_a_task_workers_claude_hands_it_over_through_its_own_hook(self):
        # SHEP-139: a Claude worker gets `shepherdr-task _allow` in its --settings (own_argv), so a machine without this hook in
        # ~/.claude/settings.json still asks on the card; where both run, this copy steps aside for the chained one
        sys_path = os.path.join(ROOT, "mods", "tasks", "bin")
        code = f"import sys; sys.path.insert(0, {sys_path!r}); from shepherdr_task.launch import own_argv; import json; print(json.dumps(own_argv(['claude', 'go'])))"
        argv = json.loads(subprocess.run(["python3", "-c", code], capture_output=True, text=True, check=True).stdout)
        self.term({"state": "live", "status": "working", "argv": ["sh", "-c", "x", *argv]})
        self.assertEqual(self.out(self.start()), b"")
        self.assertIsNone(self.waiting(0.2))
        p = self.start(SHEPHERDR_ASK_CHAINED="1")
        self.assertIsNotNone(self.waiting())
        p.kill()
        p.wait()
        p.stdout.close()

    def test_an_assistant_with_its_own_hook_has_one_card(self):
        # dmalis/shepherdr#670: an Assistant's launch carries this hook with its day (core/ask-wait.js argvFor): the
        # settings file's copy (its 30 minutes) steps aside, and the launch's own copy asks on the card
        argv = json.loads(subprocess.run(["bun", "-e", "import { argvFor } from './core/agents.js'; console.log(JSON.stringify("
                                          "argvFor({ agent: 'claude', model: 'opus' }, { agent: null, argv: [] }).argv))"],
                                         capture_output=True, text=True, check=True, cwd=ROOT).stdout)
        self.term({"state": "live", "status": "working", "argv": argv})
        self.assertEqual(self.out(self.start()), b"")
        self.assertIsNone(self.waiting(0.2))
        st = json.loads(argv[argv.index("--settings") + 1])
        [entry] = st["hooks"]["PermissionRequest"]
        self.assertEqual(entry["hooks"][0]["timeout"], 86400)
        # its own command, as Claude Code runs it in a shell: the launch's copy, chained, waits on the card
        cmd = entry["hooks"][0]["command"].replace('"$HOME/.local/share/shepherdr/hooks/ask-hook.sh"', HOOK)
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": self.tmp, "HERDR_APP_HOME": self.app,
             "HC_TERMINAL_ID": "t9", "FAKE_HC_STATE": self.state}
        p = subprocess.Popen(["sh", "-c", cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=e, start_new_session=True)
        self.addCleanup(lambda: (os.killpg(p.pid, signal.SIGKILL), p.wait(), p.stdout.close()))
        p.stdin.write(json.dumps(REQ).encode())
        p.stdin.close()
        self.assertIsNotNone(self.waiting())

    def test_an_assistant_started_by_the_service_asks_once_and_waits_a_day(self):
        # dmalis/shepherdr#670's review: a four-option question through the service's real start line for an
        # Assistant, as its template's own `claude` and as a Settings pick (argvFor): a stand-in for Claude Code runs
        # both copies of the hook, its settings file's (the installer's, 30 minutes) and its launch's own, as Claude
        # Code does. One card, and the copy that waits on it is the one with the day: still waiting after 30 minutes.
        js = ("import { wrappedCommand } from './core/clean-env.js'; import { withVision } from './core/vision-start.js';"
              "import { argvFor } from './core/agents.js';"
              "const w = (a) => (/^[\\w@%+=:,./-]+$/.test(a) ? a : `'${String(a).replace(/'/g, `'\\\\''`)}'`);"
              "console.log(JSON.stringify([withVision(wrappedCommand('claude')),"
              " withVision(wrappedCommand(argvFor({ agent: 'claude', model: 'opus' }, { agent: null, argv: [] }).argv.map(w).join(' ')))]))")
        starts = json.loads(subprocess.run(["bun", "-e", js], capture_output=True, text=True, check=True, cwd=ROOT).stdout)
        home = os.path.join(self.tmp, "home")
        local = os.path.join(home, ".local")
        os.makedirs(os.path.join(local, "bin"))
        os.makedirs(os.path.join(local, "share", "shepherdr"))
        os.symlink(os.path.join(ROOT, "hooks"), os.path.join(local, "share", "shepherdr", "hooks"))
        os.symlink(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task"), os.path.join(local, "bin", "shepherdr-task"))
        # Claude Code's part: each PermissionRequest hook under sh -c with the ask on stdin, its settings file's first
        with open(os.path.join(local, "bin", "claude"), "w") as f:
            f.write("#!/usr/bin/env python3\n"
                    "import json, os, subprocess, sys, threading, time\n"
                    "a = sys.argv[1:]\n"
                    "if '--help' in a or '--version' in a: sys.exit(0)\n"
                    "st = json.loads(a[a.index('--settings') + 1]) if '--settings' in a else {}\n"
                    "hooks = [{'command': os.environ['FILE_HOOK'], 'timeout': 1800}]\n"
                    "hooks += [h for e in st.get('hooks', {}).get('PermissionRequest', []) for h in e.get('hooks', [])]\n"
                    "ran = open(os.environ['RAN'], 'a', buffering=1)\n"
                    "def run(h):\n"
                    "    p = subprocess.Popen(['sh', '-c', h['command']], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)\n"
                    "    p.stdin.write(os.environ['ASK'].encode()); p.stdin.close()\n"
                    "    ran.write(json.dumps({'timeout': h.get('timeout'), 'pid': p.pid}) + '\\n')\n"
                    "    p.wait(); ran.write(json.dumps({'ended': p.pid}) + '\\n')\n"
                    "for h in hooks: threading.Thread(target=run, args=(h,), daemon=True).start()\n"
                    "time.sleep(120)\n")
        os.chmod(os.path.join(local, "bin", "claude"), 0o755)
        four = {**REQ, "tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": "Which way?", "header": "Way",
                "options": [{"label": "North"}, {"label": "East"}, {"label": "South"}, {"label": "West"}]}]}}
        for n, start in enumerate(starts):
            with self.subTest(start=("the template's own claude", "a Settings pick")[n]):
                shutil.rmtree(self.asks, ignore_errors=True)
                self.later(0)
                ran = os.path.join(self.tmp, f"ran{n}")
                # hc's record of it: the start line under sh -c, as herdr-core runs a template's command
                self.term({"state": "live", "status": "blocked", "argv": ["sh", "-c", start]})
                env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": home, "HERDR_APP_HOME": self.app, "HC_TERMINAL_ID": "t9",
                       "FAKE_HC_STATE": self.state, "SHEPHERDR_TASK_STORE": os.path.join(self.tmp, "store"),
                       "HC_SESSION": "ask-hook-test", "SHEPHERDR_SESSION": "ask-hook-test", "RAN": ran,
                       "ASK": json.dumps(four), "FILE_HOOK": f"sh '{HOOK}'"}
                p = subprocess.Popen(["sh", "-c", start], cwd=self.tmp, env=env, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
                self.addCleanup(lambda p=p: (os.killpg(p.pid, signal.SIGKILL), p.wait()))

                def rows():
                    try:
                        with open(ran) as f:
                            return [json.loads(x) for x in f]
                    except OSError:
                        return []
                end = time.time() + 30
                while time.time() < end and not (len([r for r in rows() if "pid" in r]) >= 2 and any("ended" in r for r in rows())):
                    time.sleep(0.1)
                time.sleep(1)
                gone = {r["ended"] for r in rows() if "ended" in r}
                waits = [r["timeout"] for r in rows() if "pid" in r and r["pid"] not in gone]
                self.assertEqual(waits, [86400], rows())   # the settings file's copy stepped aside; the day's waits
                req = os.path.join(self.asks, "req")
                self.assertEqual(len(os.listdir(req)), 1)
                self.later(31 * 60)   # past the settings file's 30 minutes: still its card
                time.sleep(1.5)
                self.assertEqual(len([f for f in os.listdir(req) if f.endswith(".json")]), 1)
                os.killpg(p.pid, signal.SIGKILL)

    def test_codex_on_approve_for_me_gets_no_card(self):
        # #1464: an Assistant on Codex's Approve for me: Codex runs this before its own review, which answers, so no
        # card waits on the person; the same Codex on Auto still asks on it
        self.term({"state": "live", "status": "working", "argv": ["codex", "--no-daemon", "--approve-for-me"]})
        self.assertEqual(self.out(self.start()), b"")
        self.assertIsNone(self.waiting(0.2))
        self.term({"state": "live", "status": "working", "argv": ["codex", "--no-daemon", "-s", "workspace-write", "-a", "on-request"]})
        p = self.start()
        self.assertIsNotNone(self.waiting())
        p.kill()
        p.wait()
        p.stdout.close()

    def test_a_brief_that_names_the_hook_is_no_worker_hook(self):
        # only the --settings that follows the flag counts, not any argument that mentions it
        self.term({"state": "live", "status": "working", "argv": ["claude", "fix ` _allow --command ` in launch.py"]})
        p = self.start()
        self.assertIsNotNone(self.waiting())
        p.kill()
        p.wait()
        p.stdout.close()

    def test_without_hc_only_while_a_chat_shows_it(self):
        # no hc or jq: it can't tell the terminal answered, so only a fresh flag brings the card
        env = {"PATH": "/usr/bin:/bin" if not os.path.exists("/usr/bin/hc") else "/bin"}
        shutil.rmtree(self.bin)
        out = self.out(self.start(**env))
        self.assertEqual(out, b"")
        self.assertIsNone(self.waiting(0.2))

    # #1078 #1137 #1141 #1145 #1146: Codex shows nothing while its hook waits (only "Running hook", the task Working),
    # so a card no window or web page picked up (seen/<id>) goes back to Codex's own prompt in seconds, not 30 minutes.
    CODEX_REQ = {**REQ, "turn_id": "turn-1", "session_id": "s-1"}

    def test_codex_ask_nobody_shows_goes_back_to_its_terminal_fast(self):
        t0 = time.time()
        p = self.start(req=self.CODEX_REQ, SHEPHERDR_ASK_SEEN_WAIT="1")
        ask = self.waiting()
        self.assertIsNotNone(ask, "it still asks the chat first")
        self.assertEqual(self.out(p, timeout=10), b"", "no decision: Codex asks in its terminal")
        self.assertLess(time.time() - t0, 8)
        with open(os.path.join(self.asks, "end", ask)) as f:
            self.assertIn("Codex asks in its terminal", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.asks, "req", ask + ".json")), "its card closes")

    def test_codex_ask_a_card_shows_waits_for_its_answer(self):
        p = self.start(req=self.CODEX_REQ, SHEPHERDR_ASK_SEEN_WAIT="1")
        ask = self.waiting()
        os.makedirs(os.path.join(self.asks, "seen"), exist_ok=True)
        open(os.path.join(self.asks, "seen", ask), "w").close()
        time.sleep(2)
        self.assertIsNone(p.poll(), "a card shows it: still waiting for the person")
        with open(os.path.join(self.asks, "ans", ask + ".json"), "w") as f:
            f.write(ALLOW)
        self.assertEqual(json.loads(self.out(p)), json.loads(ALLOW))
        self.assertFalse(os.path.exists(os.path.join(self.asks, "seen", ask)), "its mark goes with it")

    def test_claude_ask_nobody_shows_keeps_waiting(self):
        # Claude shows its own prompt meanwhile: its card stays for a person who opens the chat later
        p = self.start(SHEPHERDR_ASK_SEEN_WAIT="1")
        self.assertIsNotNone(self.waiting())
        time.sleep(2)
        self.assertIsNone(p.poll())
        p.kill()
        p.wait()
        p.stdout.close()

    # dmalis/shepherdr#670: the Assistant's question asked at 08:38 had its card for exactly 30 minutes: at 09:08 Claude
    # Code's timeout for this hook stopped it, Claude asked only in its terminal, and the hook wrote "Declined or
    # interrupted in the terminal". Claude's card now waits a day; a stop by the timeout says the wait ran out.

    def test_a_claude_question_still_has_its_card_after_30_minutes(self):
        p = self.start()
        ask = self.waiting()
        self.term({"state": "live", "status": "blocked", "argv": ["claude"]})
        self.later(31 * 60)
        time.sleep(1.5)
        self.assertIsNone(p.poll(), "Claude Code's card still waits for the person")
        self.assertTrue(os.path.exists(os.path.join(self.asks, "req", ask + ".json")))
        with open(os.path.join(self.asks, "ans", ask + ".json"), "w") as f:
            f.write(ALLOW)
        self.assertEqual(json.loads(self.out(p)), json.loads(ALLOW))

    def test_stopped_by_the_clis_timeout_says_the_wait_ran_out(self):
        # the CLI stops the hook (SIGTERM) and still asks on its screen (blocked), with no answer in its log
        p = self.start()
        ask = self.waiting()
        self.term({"state": "live", "status": "blocked", "argv": ["claude"]})
        time.sleep(0.5)
        self.later(30 * 60)
        p.terminate()
        self.assertEqual(self.out(p), b"")
        self.assertEqual(self.ended(ask), "No answer in the app in 30 minutes, so it waits in its terminal")

    def test_declined_in_the_terminal_still_says_so(self):
        # a No or an Esc there: Claude stops the hook too, and stops asking
        p = self.start()
        ask = self.waiting()
        self.term({"state": "live", "status": "blocked", "argv": ["claude"]})
        time.sleep(0.5)
        self.term({"state": "live", "status": "idle", "argv": ["claude"]})
        p.terminate()
        self.out(p)
        self.assertEqual(self.ended(ask), "Declined or interrupted in the terminal")

    def test_its_own_limit_ends_a_day_for_claude_and_30_minutes_for_codex(self):
        p = self.start()
        ask = self.waiting()
        self.later(24 * 3600)
        self.assertEqual(self.out(p), b"", "no decision: Claude asks in its terminal")
        self.assertEqual(self.ended(ask), "No answer in the app in 24 hours, so it waits in its terminal")
        self.later(0)
        p = self.start(req=self.CODEX_REQ, SHEPHERDR_ASK_SEEN_WAIT="60")
        ask = self.waiting()
        self.later(30 * 60)
        self.assertEqual(self.out(p), b"")
        self.assertEqual(self.ended(ask), "No answer in the app in 30 minutes, so it waits in its terminal")

    def test_a_workers_hook_ends_its_own_wait_before_the_launch_gives_up(self):
        # a worker runs the hook under its launch's own timeout (launch.ask_card): killed at that deadline, it left its
        # request open (a card nothing could answer any more) and no end. It now ends its wait first and says so.
        from unittest import mock
        sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
        from shepherdr_task import launch
        e = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": self.tmp, "HERDR_APP_HOME": self.app,
             "HC_TERMINAL_ID": "t9", "FAKE_HC_STATE": self.state}
        with mock.patch.object(launch, "CLAUDE_ASK_TIMEOUT", 25), mock.patch.object(launch, "ask_hook", return_value=HOOK), \
                mock.patch.dict(os.environ, e):
            began = time.time()
            self.assertEqual(launch.ask_card(json.dumps(REQ).encode()), "", "no decision: Claude asks in its terminal")
        self.assertLess(time.time() - began, 14, "it ended its own wait, before the launch's")
        self.assertEqual(os.listdir(os.path.join(self.asks, "req")), [], "no request is left open")
        [ask] = os.listdir(os.path.join(self.asks, "end"))
        self.assertEqual(self.ended(ask), "No answer in the app in 5 seconds, so it waits in its terminal")


if __name__ == "__main__":
    unittest.main()
