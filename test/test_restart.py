"""service/restart.sh for another machine's agent: it runs there, over hc (SHEP-107)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest

def read(p):
    with open(p) as f:
        return f.read()


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "service", "restart.sh")

# A fake hc: logs each call (and what came on stdin); `exec` answers as the other machine would, `machine ls` says
# whether that machine is reachable.
FAKE_HC = r"""#!/usr/bin/env bash
log=$FAKE_DIR/calls
printf '%s\n' "$*" >>"$log"
case $1 in
  exec)
    cat >"$FAKE_DIR/stdin"
    printf '%s\n' "$@" >"$FAKE_DIR/exec-args"
    [ "$FAKE_STATE" = connected ] || exit 1
    echo t9 ;;
  machine) printf '{"machines":[{"name":"vmb","state":"%s"}]}\n' "$FAKE_STATE" ;;
  *) echo "the local core was used: $*" >&2; exit 9 ;;
esac
"""


class RemoteRestart(unittest.TestCase):
    def run_script(self, state, env=None):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "bin"))
        hc = os.path.join(d, "bin", "hc")
        with open(hc, "w") as f:
            f.write(FAKE_HC)
        os.chmod(hc, 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "FAKE_DIR": d, "FAKE_STATE": state, **(env or {})}
        r = subprocess.run(["bash", SCRIPT, "vmb/t2", json.dumps(["claude", "--model", "sonnet"])], env=e,
                           capture_output=True, text=True, timeout=30)
        return r, d

    def test_runs_on_its_machine(self):
        r, d = self.run_script("connected", {"SHEPHERDR_RESTART_CHAT": "pane1", "SHEPHERDR_RESTART_RESUME": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "vmb/t9")
        args = read(os.path.join(d, "exec-args")).split("\n")
        self.assertEqual(args[:3], ["exec", "--on", "vmb"])
        self.assertIn("SHEPHERDR_RESTART_CHAT=pane1", args)
        self.assertIn("SHEPHERDR_RESTART_RESUME=1", args)
        # the script itself goes over, with that machine's own address for the agent
        tail = args[args.index("--") + 1:]
        self.assertEqual(tail[:3], ["bash", "-s", "t2"])
        self.assertEqual(json.loads(tail[3]), ["claude", "--model", "sonnet"])
        self.assertEqual(read(os.path.join(d, "stdin")), read(SCRIPT))
        # nothing ran on this machine's core
        self.assertTrue(all(c.startswith("exec ") for c in read(os.path.join(d, "calls")).splitlines()))

    def test_no_env_without_a_chat(self):
        r, d = self.run_script("connected")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--env", read(os.path.join(d, "exec-args")).split("\n"))

    def test_offline_says_so(self):
        r, _ = self.run_script("disconnected")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(), "vmb is offline. Try again once it's back.")
        self.assertEqual(r.stdout, "")


# A fake hc for an agent on this machine: `get` answers its record, `run` logs its arguments.
LOCAL_HC = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_DIR/calls"
case $1 in
  get) echo '{"address":"t2","cwd":"/tmp","labels":{"shepherdr.chat":"vmb/p7","shepherdr.role":"coordinator"}}' ;;
  run) printf '%s\n' "$@" >"$FAKE_DIR/run-args"; echo '{"address":"t9"}' ;;
  ls) echo '{"terminals":[]}' ;;
esac
"""


class ChatLabel(unittest.TestCase):
    """The new agent's shepherdr.chat holds its pane as its own machine names it, never a window's "<machine>/<pane>"
    (GitHub #761: another machine's window then misses the pane and ends the agent)."""

    def restart(self, env):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "bin"))
        hc = os.path.join(d, "bin", "hc")
        with open(hc, "w") as f:
            f.write(LOCAL_HC)
        os.chmod(hc, 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "HERDR_APP_HOME": d, "FAKE_DIR": d, "SHEPHERDR_RESTART_RESUME": "1", **env}
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(["claude", "--resume", "s1"])], env=e,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "t9")
        return read(os.path.join(d, "run-args")).split("\n")

    def test_window_name_from_the_chat(self):
        self.assertIn("shepherdr.chat=p7", self.restart({"SHEPHERDR_RESTART_CHAT": "vmb/p7"}))

    def test_window_name_from_its_label(self):
        args = self.restart({})
        self.assertIn("shepherdr.chat=p7", args)
        self.assertNotIn("shepherdr.chat=vmb/p7", args)


class NoTab(unittest.TestCase):
    """GitHub #980: an Assistant the service started without the window (a web-only install, service/spaces.ts) has
    a space but no tab or chat. restart.sh quit at its first guard without a word, and the remote side dropped its
    stderr: all anyone saw was "It didn't restart". It restarts in the background under its space now, and a
    restart that can't says why, across machines too."""

    def restart(self, labels, env=None, argv=("claude", "--resume", "s1"), state="idle"):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "bin"))
        hc = os.path.join(d, "bin", "hc")
        rec = json.dumps({"address": "t2", "cwd": "/tmp", "template": "assistant", "labels": labels, "status": {"state": state}})
        with open(hc, "w") as f:
            f.write(LOCAL_HC.replace(LOCAL_HC.split("\n")[3], f"  get) echo '{rec}' ;;"))
        os.chmod(hc, 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "HERDR_APP_HOME": d, "FAKE_DIR": d, "SHEPHERDR_RESTART_RESUME": "1", **(env or {})}
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(list(argv))], env=e, capture_output=True, text=True, timeout=30)
        p = os.path.join(d, "run-args")
        return r, (read(p).split("\n") if os.path.exists(p) else None)

    def test_a_space_alone_restarts_in_the_background(self):
        r, args = self.restart({"shepherdr.space": "sp1", "shepherdr.coordinator.space": "sp1", "shepherdr.role": "coordinator"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "t9")
        self.assertIn("--keep", args)
        for label in ("shepherdr.space=sp1", "shepherdr.coordinator.space=sp1", "shepherdr.role=coordinator"):
            self.assertIn(label, args)
        self.assertFalse(any(a.startswith("shepherdr.tab=") for a in args), "no empty tab label")

    def test_chat_picker_does_not_restart_a_busy_assistant(self):
        r, args = self.restart({"shepherdr.space": "sp1"}, {"SHEPHERDR_RESTART_WHEN_IDLE": "1"}, state="working")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Wait for this turn to finish", r.stderr)
        self.assertIsNone(args)

    def test_nowhere_to_go_says_why(self):
        r, args = self.restart({"shepherdr.role": "coordinator"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("t2 has no space, tab or chat to restart into.", r.stderr)
        self.assertIsNone(args)

    def test_the_other_machine_says_why(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "bin"))
        hc = os.path.join(d, "bin", "hc")
        with open(hc, "w") as f:
            f.write(FAKE_HC.replace("    echo t9 ;;", '    [ -n "$FAKE_WHY" ] && { echo "$FAKE_WHY" >&2; exit 1; }\n    echo t9 ;;'))
        os.chmod(hc, 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "FAKE_DIR": d, "FAKE_STATE": "connected",
             "FAKE_WHY": "t2 has no space, tab or chat to restart into."}
        r = subprocess.run(["bash", SCRIPT, "vmb/t2", "[]"], env=e, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.strip(), "It didn't restart on vmb: t2 has no space, tab or chat to restart into.")


class LaunchGate(unittest.TestCase):
    """dmalis/shepherdr#754: a gated restart (SHEPHERDR_RESTART_GATE: rename's resumed restart, not the person's own)
    reads its agent's provider stop again right before its start, through the real `shepherdr-task _log-stop`: one
    there, or no way to read it, and nothing starts (fail closed), with the words why. The person's own Restart is
    never gated."""
    TASK = os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")
    LIMIT = json.dumps({"type": "assistant", "isApiErrorMessage": True, "uuid": "u1", "timestamp": "2026-11-22T10:01:00Z",
                        "error": "", "apiErrorStatus": 0,
                        "message": {"content": [{"type": "text", "text": "You've hit your usage limit · resets 3pm"}]}}) + "\n"

    def restart(self, log_text, gate=True, task=True):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "bin"))
        hc = os.path.join(d, "bin", "hc")
        with open(hc, "w") as f:
            f.write(LOCAL_HC)
        os.chmod(hc, 0o755)
        if task:
            os.symlink(self.TASK, os.path.join(d, "bin", "shepherdr-task"))
        log = os.path.join(d, "s1.jsonl")
        with open(log, "w") as f:
            f.write(log_text)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "HERDR_APP_HOME": d, "FAKE_DIR": d, "SHEPHERDR_RESTART_RESUME": "1"}
        if gate:
            e.update({"SHEPHERDR_RESTART_GATE": "1", "SHEPHERDR_RESTART_GATE_KIND": "claude", "SHEPHERDR_RESTART_GATE_LOG": log})
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(["claude", "--resume", "s1"])], env=e, capture_output=True,
                           text=True, timeout=60)
        return r, os.path.exists(os.path.join(d, "run-args"))

    def test_a_stop_in_its_log_starts_nothing_and_says_why(self):
        r, ran = self.restart(self.LIMIT)
        self.assertFalse(ran, "a gated restart started an agent its provider stopped")
        self.assertEqual(r.returncode, 1)
        self.assertIn("plan limit", r.stderr)

    def test_no_way_to_read_the_stop_starts_nothing(self):
        r, ran = self.restart("", task=False)
        self.assertFalse(ran)
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not be read", r.stderr)

    def test_a_clean_log_restarts(self):
        r, ran = self.restart("")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(ran)

    def test_the_persons_own_restart_is_never_gated(self):
        r, ran = self.restart(self.LIMIT, gate=False, task=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(ran)

    def test_the_gate_goes_along_to_another_machine(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "bin"))
        hc = os.path.join(d, "bin", "hc")
        with open(hc, "w") as f:
            f.write(FAKE_HC)
        os.chmod(hc, 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "FAKE_DIR": d, "FAKE_STATE": "connected", "SHEPHERDR_RESTART_RESUME": "1",
             "SHEPHERDR_RESTART_GATE": "1", "SHEPHERDR_RESTART_GATE_KIND": "codex", "SHEPHERDR_RESTART_GATE_LOG": "/l/s1.jsonl"}
        r = subprocess.run(["bash", SCRIPT, "vmb/t2", "[]"], env=e, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        args = read(os.path.join(d, "exec-args")).split("\n")
        for v in ("SHEPHERDR_RESTART_GATE=1", "SHEPHERDR_RESTART_GATE_KIND=codex", "SHEPHERDR_RESTART_GATE_LOG=/l/s1.jsonl"):
            self.assertIn(v, args)


class Bash32(unittest.TestCase):
    """macOS's /bin/bash is 3.2, without bash 4's mapfile and readarray (GitHub #736): restart.sh still restarts."""

    def restart(self, env):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "bin"))
        hc = os.path.join(d, "bin", "hc")
        with open(hc, "w") as f:
            f.write(LOCAL_HC)
        os.chmod(hc, 0o755)
        # BASH_ENV runs before the script: it takes bash 4's builtins away, as on bash 3.2.
        old = os.path.join(d, "bash32")
        with open(old, "w") as f:
            f.write("enable -n mapfile readarray\n")
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "HERDR_APP_HOME": d, "FAKE_DIR": d, "BASH_ENV": old, **env}
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(["claude", "--model", "a b"])], env=e,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "t9")
        return r, read(os.path.join(d, "run-args")).split("\n")

    def test_resume(self):
        r, args = self.restart({"SHEPHERDR_RESTART_RESUME": "1"})
        self.assertNotIn("command not found", r.stderr)
        self.assertEqual(args[args.index("shepherdr-clean") + 1:][:3], ["claude", "--model", "a b"])

    def test_handoff(self):
        r, args = self.restart({})
        self.assertNotIn("command not found", r.stderr)
        self.assertIn("shepherdr.agent=claude", args)


BARE_HC = r"""#!/usr/bin/env bash
case $1 in
  get) echo '{"address":"t2","cwd":"/tmp","labels":{"shepherdr.space":"s1","shepherdr.tab":"t1"}}' ;;
  run) printf '%s\n' "$@" >"$FAKE_DIR/run-args"
       for a in "$@"; do f="$HOME/.config/herdr-core/templates/$a.md"; [ -f "$f" ] && cp "$f" "$FAKE_DIR/one.md"; done
       echo '{"address":"t9","first_message":{"sent":true}}' ;;
esac
"""


class BarePath(unittest.TestCase):
    """GitHub #1431: a herdr-core started outside a login shell (launchd, ssh) runs restart.sh, and every terminal it
    starts, with only /usr/bin:/bin. hc and claude live in ~/.local/bin: the script finds hc there, and the new agent's
    command finds claude where a fresh start does (core/clean-env.js AGENT_PATH)."""

    def restart(self, env, mcp=None):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        own = os.path.join(d, ".local", "bin")
        os.makedirs(own)
        os.makedirs(os.path.join(d, ".config", "herdr-core", "templates"))
        tools = [("hc", BARE_HC), ("claude", "#!/bin/sh\necho \"claude ran $*\"\n")] + ([("shepherdr-mcp", mcp)] if mcp else [])
        for name, body in tools:
            with open(os.path.join(own, name), "w") as f:
                f.write(body)
            os.chmod(os.path.join(own, name), 0o755)
        jq = shutil.which("jq")
        os.symlink(jq, os.path.join(own, "jq"))   # wherever jq is, not on the bare PATH unless it's in /usr/bin
        bare = {"PATH": "/usr/bin:/bin", "HOME": d}
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(["claude", "--model", "sonnet"])],
                           env={**bare, "FAKE_DIR": d, **env}, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "t9")
        return d, bare, read(os.path.join(d, "run-args")).split("\n")

    def test_resume(self):
        d, bare, args = self.restart({"SHEPHERDR_RESTART_RESUME": "1"})
        cmd = args[args.index("--") + 1:-1]
        ran = subprocess.run(cmd, env=bare, capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.stdout.strip(), "claude ran --model sonnet", ran.stderr)

    # MCP Apps: the restarted agent's MCP servers go behind shepherdr-mcp (its --wrap there), in the resume and the handoff
    FAKE_WRAP = ("#!/bin/sh\n[ \"$1\" = --wrap ] || exit 2; shift 2\n"
                 "a=$1; shift; printf \"%s --mcp-config '/x/a b.json'\" \"$a\"; for w; do printf \" %s\" \"$w\"; done; echo\n")

    def test_resume_wraps_its_mcp_servers(self):
        d, bare, args = self.restart({"SHEPHERDR_RESTART_RESUME": "1"}, mcp=self.FAKE_WRAP)
        cmd = args[args.index("--") + 1:-1]
        ran = subprocess.run(cmd, env=bare, capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.stdout.strip(), "claude ran --mcp-config /x/a b.json --model sonnet", ran.stderr)

    def test_handoff_wraps_its_mcp_servers(self):
        d, bare, _ = self.restart({}, mcp=self.FAKE_WRAP)
        line = next(x for x in read(os.path.join(d, "one.md")).splitlines() if x.startswith("command: "))
        ran = subprocess.run(["sh", "-c", line[len("command: "):]], env=bare, capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.stdout.strip(), "claude ran --mcp-config /x/a b.json --model sonnet", ran.stderr)

    def test_a_failing_wrap_starts_it_as_it_was(self):
        d, bare, _ = self.restart({}, mcp="#!/bin/sh\nexit 1\n")
        line = next(x for x in read(os.path.join(d, "one.md")).splitlines() if x.startswith("command: "))
        ran = subprocess.run(["sh", "-c", line[len("command: "):]], env=bare, capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.stdout.strip(), "claude ran --model sonnet", ran.stderr)

    def test_same_wrap_as_a_fresh_start(self):
        js = re.search(r"export const MCP_WRAP = `(.*)`;", read(os.path.join(ROOT, "core", "clean-env.js"))).group(1)
        sh = re.search(r"^mcpwrap='(.*)'$", read(SCRIPT), re.M).group(1)
        self.assertEqual(sh, js)

    def test_same_path_as_a_fresh_start(self):
        js = re.search(r"export const AGENT_PATH = `(.*)`;", read(os.path.join(ROOT, "core", "clean-env.js"))).group(1)
        sh = re.search(r"^apath='(.*)'$", read(SCRIPT), re.M).group(1)
        self.assertEqual(sh, js.replace("\\$", "$"))

    def test_handoff(self):
        d, bare, _ = self.restart({})
        line = next(x for x in read(os.path.join(d, "one.md")).splitlines() if x.startswith("command: "))
        ran = subprocess.run(["sh", "-c", line[len("command: "):]], env=bare, capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.stdout.strip(), "claude ran --model sonnet", ran.stderr)


# A coordinator (t2) in tab t1 with one worker it started (t5, its child) and one an earlier coordinator started (t6,
# still the child of that one, t0, and found by the tab's shepherdr.coordinator label).
INHERIT_HC = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_DIR/calls"
case $1 in
  get) case $2 in
         t2) echo '{"address":"t2","cwd":"/tmp","template":"assistant","labels":{"shepherdr.space":"s1","shepherdr.tab":"t1","shepherdr.role":"coordinator"}}' ;;
         *) echo "{\"address\":\"$2\",\"name\":\"worker $2\"}" ;;
       esac ;;
  ls) case "$*" in
        *--label*) echo '{"terminals":[{"address":"t6","parent":"t0"},{"address":"t2"}]}' ;;
        *) echo '{"terminals":[{"address":"t5","parent":"t2"},{"address":"t6","parent":"t0"},{"address":"t7","parent":"t3"}]}' ;;
      esac ;;
  run) printf '%s\n' "$@" >"$FAKE_DIR/run-args"
       for a in "$@"; do f="$HOME/.config/herdr-core/templates/$a.md"; [ -f "$f" ] && cp "$f" "$FAKE_DIR/one.md"; done
       echo '{"address":"t9","first_message":{"sent":true}}' ;;
esac
"""


class InheritedWorkers(unittest.TestCase):
    """dmalis/shepherdr#211: herdr-core sets a terminal's parent only as it starts (hc run --parent), and hc has no
    way to move a live one, so the workers a restarted coordinator leaves keep the coordinator that started them as
    their parent (it, or for one an earlier coordinator started, that one). The new coordinator's
    hc wait --children any returns at once without them: its handoff names them, says so, and says how to watch
    them (hc wait <t>)."""

    def handoff(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "bin"))
        os.makedirs(os.path.join(d, ".config", "herdr-core", "templates"))
        with open(os.path.join(d, "bin", "hc"), "w") as f:
            f.write(INHERIT_HC)
        os.chmod(os.path.join(d, "bin", "hc"), 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "HERDR_APP_HOME": d, "FAKE_DIR": d}
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(["claude"])], env=e, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "t9")
        return read(os.path.join(d, "one.md")), read(os.path.join(d, "calls"))

    def test_names_the_inherited_workers_and_how_to_wait_on_them(self):
        msg, _ = self.handoff()
        self.assertIn("still running: t5 (worker t5) t6 (worker t6).", msg)
        # A whole address, not a substring: the message names the saved screen's path in a random temp folder
        # (one run's was tmp5t7c3yjw).
        self.assertNotRegex(msg, r"\bt7\b", "another coordinator's child isn't this one's")
        self.assertIn("herdr-core keeps the coordinator that started each as its parent, so hc wait --children any "
                      "doesn't cover them: watch each by its address with hc wait <t>", msg)
        self.assertNotIn("children of t2", msg, "t6 is t0's child, not t2's")

    def test_they_keep_the_tab_label_the_next_restart_finds_them_by(self):
        _, calls = self.handoff()
        for w in ("t5", "t6"):
            self.assertIn(f"label {w} shepherdr.coordinator=t1", calls)

    def test_hc_still_has_no_way_to_move_a_child(self):
        # The seam this relies on: if herdr-core gains a documented way to change a live terminal's parent (hc
        # label is labels only), the restart should move its workers instead of explaining.
        hc = shutil.which("hc")
        if not hc:
            self.skipTest("no hc here")
        moves = re.compile(r"(?i)(\bre-?parent|\badopt|--parent\b)")
        self.assertRegex("      --parent <PARENT>    Parent terminal", moves)   # the pattern does catch an option
        for cmd in (["label", "--help"], ["--help"]):
            r = subprocess.run([hc, *cmd], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Usage", r.stdout, " ".join(cmd))
            self.assertNotRegex(r.stdout, moves, " ".join(cmd))


# Codex's animated start: hc couldn't deliver the template's first message (first_message.sent false), so restart.sh
# waits, then sends the handoff itself. t9 is the new Codex; FAKE_SEND_RC is hc send's answer.
LATE_HC = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_DIR/calls"
case $1 in
  get) case $2 in
         t2) echo '{"address":"t2","cwd":"/tmp","labels":{"shepherdr.space":"s1","shepherdr.tab":"t1"},"status":{"app":"codex"}}' ;;
         t9) echo '{"address":"t9","state":"live","foreground":{"name":"codex"}}' ;;
       esac ;;
  run) echo '{"address":"t9","first_message":{"sent":false}}' ;;
  send) exit "${FAKE_SEND_RC:-0}" ;;
esac
"""

# shepherdr-task's two hidden helpers it uses: `_on-menu <t>` (FAKE_MENU=1: its own menu is open, exit 0; =unread: its
# screen can't be read, exit 3; else 1) and `_hold <t> [--long]` (FAKE_OLD=1: a shepherdr-task without --long)
LATE_HT = r"""#!/bin/sh
printf '%s\n' "$*" >>"$FAKE_DIR/calls"
case $1 in
  _on-menu) case ${FAKE_MENU:-} in 1) exit 0 ;; unread) exit 3 ;; *) exit 1 ;; esac ;;
  _hold) [ -n "${3:-}" ] && [ "${FAKE_OLD:-}" = 1 ] && exit 2
         cat >"$FAKE_DIR/held-$2" ;;
  *) exit 2 ;;
esac
"""


class LateHandoff(unittest.TestCase):
    """dmalis/shepherdr#495's review: the late handoff (an agent whose start hc couldn't wait out) was typed with hc
    send once its foreground was the agent, though that agent could be showing its own menu by then (Codex's
    rate-limit model switch), whose highlighted choice the send's Enter would pick. It waits for the person now, as
    every other send: held for shepherdr-task's scheduler, which sends it once the menu is answered."""

    def restart(self, shepherdr_task=True, **env):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "bin"))
        for name, body in (("hc", LATE_HC), *((("shepherdr-task", LATE_HT),) if shepherdr_task else ())):
            with open(os.path.join(d, "bin", name), "w") as f:
                f.write(body)
            os.chmod(os.path.join(d, "bin", name), 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "HERDR_APP_HOME": d, "FAKE_DIR": d, **env}
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(["codex"])], env=e, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "t9")
        held = os.path.join(d, "held-t9")
        self.stderr = r.stderr
        return read(os.path.join(d, "calls")).splitlines(), (read(held) if os.path.exists(held) else None)

    def sends(self, calls):
        return [c for c in calls if c.startswith("send ")]

    def test_on_its_own_menu_the_handoff_waits(self):
        calls, held = self.restart(FAKE_MENU="1")
        self.assertIn("_on-menu t9", calls)
        self.assertFalse(self.sends(calls), "nothing typed into the menu")
        self.assertIn("_hold t9 --long", calls, "kept for days, while the menu waits on the person")
        self.assertIn("You are taking over this tab from codex (t2)", held)

    def test_with_no_menu_it_is_sent_as_before(self):
        calls, held = self.restart()
        self.assertEqual(calls.index("_on-menu t9") + 1, calls.index(self.sends(calls)[0]))
        self.assertIsNone(held)

    def test_a_screen_it_cannot_read_waits_too(self):
        # review round 1: only a screen read and found clear is typed into
        calls, held = self.restart(FAKE_MENU="unread")
        self.assertFalse(self.sends(calls))
        self.assertIn("You are taking over this tab", held)

    def test_one_hc_refused_waits_too(self):
        # hc send refuses a program that's blocked (a start screen still open): held, not lost
        calls, held = self.restart(FAKE_SEND_RC="1")
        self.assertIn("You are taking over this tab", held)

    def test_an_older_herdr_task_holds_it_the_usual_way(self):
        calls, held = self.restart(FAKE_MENU="1", FAKE_OLD="1")
        self.assertEqual([c for c in calls if c.startswith("_hold")], ["_hold t9 --long", "_hold t9"])
        self.assertIn("You are taking over this tab", held)

    def test_without_a_herdr_task_nothing_is_typed_and_it_says_so(self):
        calls, held = self.restart(shepherdr_task=False)
        self.assertFalse(self.sends(calls), "no screen read: no Enter")
        self.assertIsNone(held)
        self.assertIn("t9 didn't get its handoff (its own menu may be open): its last screen is in ", self.stderr)
class Reset(unittest.TestCase):
    """Reset (a space's menu, Agents.reset): the Assistant starts again with a new conversation and only its starting
    instructions, the template's words, never a handoff from the old one (its screen or log); a plain restart that
    can't resume still gets the handoff."""

    def restart(self, env):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        os.makedirs(os.path.join(d, "bin"))
        tpl = os.path.join(d, ".config", "herdr-core", "templates")
        os.makedirs(tpl)
        with open(os.path.join(tpl, "assistant.md"), "w") as f:
            f.write("---\nname: assistant\ncommand: claude\n---\nYou are Shepherdr in this space.\n")
        rec = json.dumps({"address": "t2", "cwd": "/tmp", "template": "assistant",
                          "labels": {"shepherdr.space": "sp1", "shepherdr.coordinator.space": "sp1", "shepherdr.role": "coordinator"}})
        with open(os.path.join(d, "bin", "hc"), "w") as f:
            f.write(BARE_HC.replace(BARE_HC.split("\n")[2], f"  get) echo '{rec}' ;;"))
        os.chmod(os.path.join(d, "bin", "hc"), 0o755)
        e = {"PATH": f"{d}/bin:/usr/bin:/bin", "HOME": d, "HERDR_APP_HOME": d, "FAKE_DIR": d, **env}
        r = subprocess.run(["bash", SCRIPT, "t2", json.dumps(["claude", "--model", "sonnet"])], env=e, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "t9")
        one = read(os.path.join(d, "one.md"))
        return one[one.index("\n---\n") + 5:], d

    def test_reset_gets_only_its_instructions(self):
        body, d = self.restart({"SHEPHERDR_RESTART_FRESH": "1"})
        self.assertEqual(body.strip(), "You are Shepherdr in this space.")
        self.assertFalse(os.path.exists(os.path.join(d, "data", "coordinator", "handoff")), "no screen kept for a reset")
        self.assertTrue(any(a.startswith("shepherdr-reset-") for a in read(os.path.join(d, "run-args")).split("\n")), "its chat says New session")

    def test_a_restart_still_hands_over(self):
        body, _ = self.restart({})
        self.assertTrue(body.startswith("You are Shepherdr in this space.\n\nYou are taking over this tab"), body)


if __name__ == "__main__":
    unittest.main()
