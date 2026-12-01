"""3.2.27's move from Shepherdr's old herdr- names to shepherdr- (mods/tasks/bin/shepherdr_task/rename.py), on a throwaway
home with a fake hc and fake agent CLIs: what it changes, what it keeps for agents started before the update, that it
backs up and logs, that a second run changes nothing, and that Herdr's own names (herdr-core, the Herdr app,
herdr.dev) are never touched."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import rename  # noqa: E402


class Words(unittest.TestCase):
    def test_ours_renamed_herdrs_kept(self):
        self.assertEqual(rename.modern("run herdr-task ready X; herdr-artifact publish; herdr-mcp flowbound"),
                         "run shepherdr-task ready X; shepherdr-artifact publish; shepherdr-mcp flowbound")
        self.assertEqual(rename.modern('<herdr-news task="a">x</herdr-news> &lt;/herdr-assistant'),
                         '<shepherdr-news task="a">x</shepherdr-news> &lt;/shepherdr-assistant')
        self.assertEqual(rename.modern("hc run --label herdr.task=$HERDR_BROWSER_TASK --label herdr.role=reviewer"),
                         "hc run --label shepherdr.task=$SHEPHERDR_BROWSER_TASK --label shepherdr.role=reviewer")
        self.assertEqual(rename.modern("~/.local/share/herdr/ask/ask-hook.sh"), "~/.local/share/shepherdr-tools/ask/ask-hook.sh")
        theirs = ("herdr-core, hc and ~/.config/herdr-core/templates; ~/.config/herdr-app and its herdr-app document; "
                  "https://herdr.dev; HERDR_APP_HOME; HERDR_RELEASES_URL; the Herdr app")
        self.assertEqual(rename.modern(theirs), theirs)
        self.assertFalse(rename.old_in(theirs))
        self.assertTrue(rename.old_in("herdr-automations"))


def fake_hc(terminals, calls):
    def hc(*args):
        calls.append(list(args))
        if args[:1] == ("ls",):
            return 0, json.dumps({"terminals": [{"address": k["address"], "name": k.get("name", "")} for k in terminals]})
        if args[:1] == ("get",):
            k = next((k for k in terminals if k["address"] == args[1]), None)
            return (0, json.dumps(k)) if k else (1, "")
        if args[:1] == ("label",):
            k = next(k for k in terminals if k["address"] == args[1])
            for kv in args[2:]:
                n, _, v = kv.partition("=")
                if v:
                    k["labels"][n] = v
                else:
                    k["labels"].pop(n, None)
            return 0, ""
        if args[:1] in (("kill",), ("rm",)):
            terminals[:] = [k for k in terminals if k["address"] != args[1]] if args[0] == "rm" else terminals
            return 0, ""
        return 1, ""
    return hc


class Move(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rename-home-")
        self.state = os.path.join(self.home, ".local", "state", "shepherdr")
        self.store = os.path.join(self.home, ".local", "share", "shepherdr", "tasks")
        os.makedirs(self.store)
        self.bin = os.path.join(self.home, ".local", "bin")
        os.makedirs(self.bin)
        self.src = os.path.join(self.home, ".local", "share", "shepherdr", "bin")
        os.makedirs(self.src)
        for tool in rename.TOOLS:
            new = os.path.join(self.src, f"shepherdr-{tool}")
            with open(new, "w") as f:   # prints its name, its arguments and the variable an old agent gives it
                f.write(f'#!/bin/sh\necho "shepherdr-{tool} $* task=${{SHEPHERDR_BROWSER_TASK:-}}"\n')
            os.chmod(new, 0o755)
            os.symlink(new, os.path.join(self.bin, f"shepherdr-{tool}"))
            os.symlink("/gone/herdr-" + tool, os.path.join(self.bin, f"herdr-{tool}"))   # the old install's, dangling
        with open(os.path.join(self.bin, "herdr-task.bak"), "w") as f:
            f.write("old copy\n")
        with open(os.path.join(self.bin, "herdr-core"), "w") as f:
            f.write("herdr-core itself\n")
        # a task-only machine's synced tools
        ask = os.path.join(self.home, ".local", "share", "herdr", "ask")
        os.makedirs(ask)
        with open(os.path.join(ask, "ask-hook.sh"), "w") as f:
            f.write("# the hook\n")
        os.makedirs(os.path.join(self.home, ".local", "share", "herdr", "mcp", "bin"))
        with open(os.path.join(self.home, ".local", "share", "herdr", "mcp", "bin", "herdr-mcp"), "w") as f:
            f.write("#!/bin/sh\n")
        # herdr-core's templates folder: ours inside it, one the person changed, one per-start template
        self.tpl = os.path.join(self.home, ".config", "herdr-core", "templates")
        os.makedirs(self.tpl)
        with open(os.path.join(self.tpl, "worker.md"), "w") as f:
            f.write("You work on one task. My own line. Run `herdr-task ready` and label herdr.task=$HERDR_BROWSER_TASK in herdr-core.\n")
        with open(os.path.join(self.tpl, "herdr-assistant-x-1.md"), "w") as f:
            f.write("old start\n")
        with open(os.path.join(self.tpl, "mine.md"), "w") as f:
            f.write("the person's own template, about herdr-core\n")
        # the store: pending news and a task list (the person's words stay)
        with open(os.path.join(self.store, ".news.json"), "w") as f:
            json.dump({"t1": ['<herdr-news task="X-1" event="ready">done</herdr-news>']}, f)
        self.proj = os.path.join(self.home, "dev", "p")
        os.makedirs(self.proj)
        self.brief = "Rename herdr-task in the docs"   # the person's own words
        with open(os.path.join(self.store, "dev-x.json"), "w") as f:
            json.dump({"prefix": "X", "folder": self.proj, "tasks": [{"id": 1, "title": self.brief, "prompt": self.brief,
                       "progress": {"text": "working", "by": "herdr"},
                       "agents": [{"address": "t1", "argv": ["claude", "--settings", '{"x":"herdr-task _allow"}']}]}]}, f)
        # Claude Code (user + local scope) and Codex, each with a server behind herdr-mcp
        with open(os.path.join(self.home, ".claude.json"), "w") as f:
            json.dump({"mcpServers": {"fb": {"type": "stdio", "command": "herdr-mcp", "args": ["fb", "--", "npx", "fb"]},
                                      "other": {"type": "stdio", "command": "npx", "args": ["x"]}},
                       "projects": {self.proj: {"mcpServers": {"loc": {"type": "stdio", "command": "/u/.local/bin/herdr-mcp", "args": ["loc", "--url", "https://e.example"]}}}}}, f)
        self.codex = [{"name": "fb", "enabled": True, "transport": {"type": "stdio", "command": "herdr-mcp", "args": ["fb", "--", "npx", "fb"], "env": {"PATH": "/bin"}}},
                      {"name": "keep", "enabled": True, "transport": {"type": "streamable_http", "url": "https://x.example"}}]
        with open(os.path.join(self.proj, ".mcp.json"), "w") as f:
            f.write('{"mcpServers": {"fb": {"command": "herdr-mcp", "args": ["fb"]}}}\n')
        # the home folder is a space too, but its .codex/config.toml is Codex's own: only its CLI changes it
        os.makedirs(os.path.join(self.home, ".codex"))
        self.codex_toml = '[mcp_servers.fb]\ncommand = "herdr-mcp"\n'
        with open(os.path.join(self.home, ".codex", "config.toml"), "w") as f:
            f.write(self.codex_toml)
        with open(os.path.join(self.store, "home.json"), "w") as f:
            json.dump({"prefix": "H", "folder": self.home, "tasks": []}, f)
        self.cli_calls = []
        self.sessions = ["herdr-s-sp1", "shepherdr-s-sp2", "herdr-dev-x-1"]
        self.terminals = [
            {"address": "t1", "name": "x-1-fix", "state": "live", "labels": {"herdr.task": "dev-x#1", "herdr.role": "worker", "keep.me": "1"},
             "argv": ["sh", "-c", "exec \"$@\"", "herdr-low", "env", "HERDR_BROWSER_TASK=dev-x#1", "claude"], "status": {"state": "idle"}},
            {"address": "t2", "name": "herdr-automations", "state": "live", "labels": {}, "argv": ["python3", "/u/.local/bin/herdr-task", "scheduler"]},
            {"address": "t3", "name": "", "state": "live", "labels": {"shepherdr.role": "coordinator"}, "argv": ["claude"], "template": "assistant"},
        ]
        self.hc_calls = []

    def cli(self, argv, cwd=None):
        self.cli_calls.append((argv, cwd))
        if argv[:3] == ["agent-browser", "session", "list"]:
            return 0, "Active sessions:\n" + "".join(f"  {s}\n" for s in self.sessions)
        if argv[:2] == ["agent-browser", "--session"]:
            self.sessions.remove(argv[2])
            return 0, ""
        if argv[:4] == ["codex", "mcp", "list", "--json"]:
            return 0, json.dumps(self.codex)
        if argv[:2] == ["claude", "mcp"] and argv[2] in ("remove", "add-json"):
            path = os.path.join(self.home, ".claude.json")
            with open(path) as f:
                d = json.load(f)
            scope = argv[-1]
            servers = d["mcpServers"] if scope == "user" else d["projects"][cwd]["mcpServers"]
            if argv[2] == "remove":
                servers.pop(argv[3])
            else:
                servers[argv[3]] = json.loads(argv[4])
            with open(path, "w") as f:
                json.dump(d, f)
            return 0, ""
        if argv[:3] == ["codex", "mcp", "remove"]:
            self.codex = [s for s in self.codex if s["name"] != argv[3]]
            return 0, ""
        if argv[:3] == ["codex", "mcp", "add"]:
            at = argv.index("--")
            env = dict(argv[i + 1].split("=", 1) for i in range(4, at) if argv[i] == "--env")
            self.codex.append({"name": argv[3], "enabled": True, "transport": {"type": "stdio", "command": argv[at + 1], "args": argv[at + 2:], "env": env}})
            return 0, ""
        return 1, ""

    def run_it(self, dry=False):
        return rename.migrate(home=self.home, state=self.state, store=self.store, dry=dry,
                              hc=fake_hc(self.terminals, self.hc_calls), cli=self.cli)

    def left(self):
        return rename.leftovers(home=self.home, state=self.state, store=self.store, hc=fake_hc(self.terminals, []), cli=self.cli)

    def test_moves_everything_then_nothing_is_left(self):
        res = self.run_it()
        self.assertEqual(res["waiting"], 1, res)   # t1 started before: a stand-in until it restarts
        # the helpers: the old ones gone or, for the agent still running, a stand-in
        self.assertTrue(rename.is_bridge(os.path.join(self.bin, "herdr-task")))
        self.assertFalse(os.path.lexists(os.path.join(self.bin, "herdr-task.bak")))
        self.assertTrue(os.path.isfile(os.path.join(self.bin, "herdr-core")))   # Herdr's, untouched
        # the stand-in runs the new tool with the old agent's variable passed on
        out = subprocess.run([os.path.join(self.bin, "herdr-task"), "status", "X-1"], env={"PATH": "/usr/bin:/bin", "HOME": self.home,
                             "HERDR_BROWSER_TASK": "dev-x#1"}, stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertEqual(out.strip(), "shepherdr-task status X-1 task=dev-x#1")
        # the synced tools' folder moved; while the old agent runs, the old path links there
        new = os.path.join(self.home, ".local", "share", "shepherdr-tools")
        self.assertTrue(os.path.isfile(os.path.join(new, "ask", "ask-hook.sh")))
        self.assertFalse(os.path.lexists(os.path.join(new, "mcp", "bin", "herdr-mcp")))
        self.assertEqual(os.path.realpath(os.path.join(self.home, ".local", "share", "herdr")), os.path.realpath(new))
        # templates: our words renamed, the person's own line kept, herdr-core kept; the old per-start one gone
        with open(os.path.join(self.tpl, "worker.md")) as f:
            self.assertEqual(f.read(), "You work on one task. My own line. Run `shepherdr-task ready` and label "
                                       "shepherdr.task=$SHEPHERDR_BROWSER_TASK in herdr-core.\n")
        self.assertFalse(os.path.exists(os.path.join(self.tpl, "herdr-assistant-x-1.md")))
        with open(os.path.join(self.tpl, "mine.md")) as f:
            self.assertIn("herdr-core", f.read())
        # the store: tags renamed; Shepherdr's own marks renamed, the person's words kept
        with open(os.path.join(self.store, ".news.json")) as f:
            self.assertIn("<shepherdr-news", f.read())
        with open(os.path.join(self.store, "dev-x.json")) as f:
            t = json.load(f)["tasks"][0]
        self.assertEqual((t["title"], t["prompt"]), (self.brief, self.brief))
        self.assertEqual(t["progress"]["by"], "shepherdr")
        self.assertIn("shepherdr-task _allow", t["agents"][0]["argv"][2])
        # the live terminals: labels renamed (others kept), the old scheduler ended
        self.assertEqual(self.terminals[0]["labels"], {"shepherdr.task": "dev-x#1", "shepherdr.role": "worker", "keep.me": "1"})
        self.assertNotIn("t2", [k["address"] for k in self.terminals])
        self.assertIn(["kill", "t2"], self.hc_calls)
        # browsers wait for the old agent (it may be using its own)
        self.assertIn("herdr-s-sp1", self.sessions)
        # MCP: Claude's user and local scope and Codex's, through their CLIs; the folder's own file; others untouched
        with open(os.path.join(self.home, ".claude.json")) as f:
            d = json.load(f)
        self.assertEqual(d["mcpServers"]["fb"]["command"], "shepherdr-mcp")
        self.assertEqual(d["mcpServers"]["other"]["command"], "npx")
        self.assertEqual(d["projects"][self.proj]["mcpServers"]["loc"]["command"], "/u/.local/bin/shepherdr-mcp")
        fb = next(s for s in self.codex if s["name"] == "fb")
        self.assertEqual((fb["transport"]["command"], fb["transport"]["args"], fb["transport"]["env"]),
                         ("shepherdr-mcp", ["fb", "--", "npx", "fb"], {"PATH": "/bin"}))
        with open(os.path.join(self.proj, ".mcp.json")) as f:
            self.assertIn('"shepherdr-mcp"', f.read())
        with open(os.path.join(self.home, ".codex", "config.toml")) as f:
            self.assertEqual(f.read(), self.codex_toml)   # never written by Shepherdr (the fake CLI keeps its own list)
        # backed up and logged
        backups = os.path.join(self.state, "rename-backup")
        self.assertTrue(os.path.isdir(backups))
        with open(os.path.join(self.state, "rename.log")) as f:
            self.assertIn("changed:", f.read())
        # only the old agent (and its stand-ins) left; then it restarts (a new terminal) and the next run finishes
        self.assertTrue(all("stand-in" in x or "restarted once idle" in x for x in self.left()), self.left())
        self.terminals[0] = {**self.terminals[0], "address": "t9", "argv": ["sh", "-c", "exec \"$@\"", "shepherdr-low", "claude"]}
        res = self.run_it()
        self.assertEqual(res["waiting"], 0)
        self.assertFalse(os.path.lexists(os.path.join(self.bin, "herdr-task")))
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".local", "share", "herdr")))
        self.assertEqual(self.sessions, ["shepherdr-s-sp2"])
        self.assertEqual(self.left(), [])
        # idempotent: once more changes nothing
        again = self.run_it()
        self.assertEqual((again["changed"], again["left"], again["waiting"]), ([], [], 0))

    def test_dry_run_changes_nothing(self):
        before = {os.path.join(d, f): os.path.islink(os.path.join(d, f)) for d, _, fs in os.walk(self.home) for f in fs}
        res = self.run_it(dry=True)
        self.assertTrue(res["changed"])
        after = {os.path.join(d, f): os.path.islink(os.path.join(d, f)) for d, _, fs in os.walk(self.home) for f in fs}
        self.assertEqual(before, after)
        self.assertEqual(self.terminals[0]["labels"]["herdr.task"], "dev-x#1")
        self.assertFalse(any(c[0][:3] in (["claude", "mcp", "remove"], ["codex", "mcp", "remove"]) for c in self.cli_calls))

    def test_a_codex_server_with_more_settings_is_left_for_the_person(self):
        self.codex[0]["startup_timeout_sec"] = 30
        res = self.run_it()
        self.assertTrue(any("Codex's fb" in x for x in res["left"]), res["left"])
        self.assertEqual(self.codex[0]["transport"]["command"], "herdr-mcp")

    def test_pending_is_cheap_and_settles(self):
        self.assertTrue(rename.pending(home=self.home, state=self.state))
        self.terminals = [k for k in self.terminals if k["address"] != "t1"]
        self.run_it()
        self.assertFalse(rename.pending(home=self.home, state=self.state))


class SaveMeanwhile(unittest.TestCase):
    """dmalis/shepherdr#734: a task saved while the store step runs stays in its list. The save is made the store's
    way (its lock, read, change, write) at the step's first or second read of the list: the first lands before the
    step takes the lock and is read again under it; the second waits for the lock and adds to the renamed list."""
    setUp, cli, run_it = Move.setUp, Move.cli, Move.run_it

    def test_the_lock_is_the_stores(self):
        from shepherdr_task import store
        path = os.path.join(self.store, "dev-x.json")
        self.assertEqual(rename._list_lock(path), store.lock_path(path))

    def save_meanwhile(self, at):
        from shepherdr_task import store
        path = os.path.join(self.store, "dev-x.json")
        real, reads, savers = rename._read, [], []

        def save():
            with open(store.lock_path(path), "a") as lock:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
                with open(path) as f:
                    d = json.load(f)
                d["tasks"].append({"id": 2, "title": "saved meanwhile"})
                store.write_list(path, d)

        def read(x):
            text = real(x)
            if x == path:
                reads.append(x)
                if len(reads) == at:
                    t = threading.Thread(target=save)
                    t.start()
                    t.join(0.5)      # it lands now, or waits for the step's lock
                    savers.append(t)
            return text

        with mock.patch.object(rename, "_read", read):
            self.run_it()
        for t in savers:
            t.join(5)
        self.assertTrue(savers, "the save ran")
        with open(path) as f:
            tasks = json.load(f)["tasks"]
        self.assertEqual([t["id"] for t in tasks], [1, 2], "the save made meanwhile is kept")
        self.assertEqual(tasks[0]["progress"]["by"], "shepherdr", "and the step's own change too")

    def test_a_save_before_the_lock_is_read_again(self):
        self.save_meanwhile(1)

    def test_a_save_under_the_lock_waits(self):
        self.save_meanwhile(2)

    def test_the_list_is_saved_the_stores_confirmed_way(self):
        """A new revision and operation id (the store's save receipt), written through durable.replace; a write it
        can't confirm is left for `rename` to try again, never told as done."""
        from shepherdr_task import durable
        path = os.path.join(self.store, "dev-x.json")
        with open(path) as f:
            d = json.load(f)
        with open(path, "w") as f:
            json.dump(dict(d, revision=4, operation_id="old"), f)
        calls = []
        real = durable.replace
        with mock.patch.object(durable, "replace", lambda *a: (calls.append(a[0]), real(*a))):
            self.run_it()
        with open(path) as f:
            d = json.load(f)
        self.assertEqual(d["revision"], 5)
        self.assertNotEqual(d["operation_id"], "old")
        self.assertIn(path, calls)

    def test_a_write_not_confirmed_is_left(self):
        from shepherdr_task import durable

        def fails(path, text, top=None):
            raise durable.Failed(OSError(5, "I/O error"), True)
        with mock.patch.object(durable, "replace", fails):
            res = self.run_it()
        self.assertTrue(any("dev-x.json was written but not confirmed" in x for x in res["left"]), res["left"])
        self.assertFalse(any("dev-x.json renamed" in x for x in res["changed"]), res["changed"])


class RegistrationsKept(unittest.TestCase):
    """dmalis/shepherdr#734: the MCP registrations the move changes are kept aside first, each with the agent CLI's
    own command that puts it back; the ones it leaves alone aren't listed."""
    setUp, cli, run_it = Move.setUp, Move.cli, Move.run_it

    def test_each_changed_registration_is_kept_with_its_way_back(self):
        self.run_it()
        backups = os.path.join(self.state, "rename-backup")
        (stamp,) = os.listdir(backups)
        with open(os.path.join(backups, stamp, "mcp-registrations.json")) as f:
            rows = json.load(f)
        got = {(r["agent"], r.get("scope"), r["name"]): r["put_back"] for r in rows}
        self.assertEqual(set(got), {("claude", "user", "fb"), ("claude", "local", "loc"), ("codex", None, "fb")})
        self.assertEqual(got[("claude", "user", "fb")][:4], ["claude", "mcp", "add-json", "fb"])
        self.assertEqual(json.loads(got[("claude", "user", "fb")][4])["command"], "herdr-mcp")
        self.assertEqual(got[("codex", None, "fb")], ["codex", "mcp", "add", "fb", "--env", "PATH=/bin", "--", "herdr-mcp",
                                                      "fb", "--", "npx", "fb"])

    def rows(self):
        backups = os.path.join(self.state, "rename-backup")
        (stamp,) = os.listdir(backups)
        with open(os.path.join(backups, stamp, "mcp-registrations.json")) as f:
            return json.load(f)

    def test_each_kept_one_is_marked_changed_once_its_cli_removed_it(self):
        self.run_it()
        self.assertTrue(all(r["changed"] is True for r in self.rows()), self.rows())

    def test_one_the_move_leaves_alone_is_never_kept(self):
        """The Assistant's check of #733: a disabled Codex server (or one with settings `codex mcp add` can't set
        again) is left for the person, so it isn't listed: a rollback replaying it would turn it on without them."""
        self.codex += [{"name": "off", "enabled": False, "transport": {"type": "stdio", "command": "herdr-mcp", "args": ["off"]}},
                       {"name": "slow", "enabled": True, "startup_timeout_sec": 60, "transport": {"type": "stdio", "command": "herdr-mcp", "args": ["slow"]}}]
        res = self.run_it()
        self.assertTrue(any("Codex's off still runs herdr-mcp" in x for x in res["left"]), res["left"])
        names = {(r["agent"], r["name"]) for r in self.rows()}
        self.assertNotIn(("codex", "off"), names)
        self.assertNotIn(("codex", "slow"), names)
        self.assertIn(("codex", "fb"), names)

    def test_one_its_cli_couldnt_remove_stays_unmarked(self):
        real = self.cli

        def cli(argv, cwd=None):
            if argv[:3] == ["codex", "mcp", "remove"]:
                self.cli_calls.append((argv, cwd))
                return 1, "refused"
            return real(argv, cwd)
        self.cli = cli
        self.run_it()
        by = {(r["agent"], r["name"]): r["changed"] for r in self.rows()}
        self.assertIs(by[("codex", "fb")], False)    # still the old registration: nothing to put back
        self.assertIs(by[("claude", "fb")], True)

    def test_only_the_owner_reads_it(self):
        """A server's env can hold a key: the file is 0600 and its run's folder 0700, whatever the umask."""
        old = os.umask(0o022)
        try:
            self.run_it()
        finally:
            os.umask(old)
        backups = os.path.join(self.state, "rename-backup")
        (stamp,) = os.listdir(backups)
        self.assertEqual(os.stat(os.path.join(backups, stamp)).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.join(backups, stamp, "mcp-registrations.json")).st_mode & 0o777, 0o600)

    def test_a_dry_run_keeps_nothing(self):
        self.run_it(dry=True)
        self.assertFalse(os.path.exists(os.path.join(self.state, "rename-backup")))


class AddFailsAfterTheRemove(unittest.TestCase):
    """The review of #733: an agent's CLI removed the old MCP registration but couldn't add it behind the new tool.
    It is put back as it was at once, or, if that fails too, kept for the next run to try again and named by
    leftovers (doctor). The log and the journal name the server only: its env can hold a key."""
    setUp_move, cli_ok, run_it = Move.setUp, Move.cli, Move.run_it

    def setUp(self):
        self.setUp_move()
        path = os.path.join(self.home, ".claude.json")
        with open(path) as f:
            d = json.load(f)
        d["mcpServers"]["fb"]["env"] = {"TOKEN": "s3cret-claude"}
        with open(path, "w") as f:
            json.dump(d, f)
        self.codex[0]["transport"]["env"]["KEY"] = "s3cret-codex"
        self.refuse = set()      # what fails: "new" (an add behind shepherdr-mcp), "old" (an add behind herdr-mcp)

    def cli(self, argv, cwd=None):
        if argv[:3] == ["claude", "mcp", "add-json"] or argv[:3] == ["codex", "mcp", "add"]:
            cmd = json.loads(argv[4])["command"] if argv[2] == "add-json" else argv[argv.index("--") + 1]
            if ("new" if cmd.endswith("shepherdr-mcp") else "old") in self.refuse:
                self.cli_calls.append((argv, cwd))
                return 1, "refused"
        return self.cli_ok(argv, cwd)

    def claude_fb(self):
        with open(os.path.join(self.home, ".claude.json")) as f:
            return json.load(f)["mcpServers"].get("fb")

    def codex_fb(self):
        return next((s for s in self.codex if s["name"] == "fb"), None)

    def no_secret_written(self, res):
        for path in ("rename.log", "rename.json"):
            with open(os.path.join(self.state, path)) as f:
                text = f.read()
            self.assertNotIn("s3cret", text, path)
        self.assertNotIn("s3cret", json.dumps(res))

    def pending(self):
        path = os.path.join(self.state, rename.PENDING)
        if not os.path.exists(path):
            return None
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path) as f:
            return json.load(f)

    def test_put_back_as_it_was_when_the_add_fails(self):
        self.refuse = {"new"}
        res = self.run_it()
        self.assertEqual(self.claude_fb()["command"], "herdr-mcp")
        self.assertEqual(self.claude_fb()["env"], {"TOKEN": "s3cret-claude"})
        self.assertEqual(self.codex_fb()["transport"]["command"], "herdr-mcp")
        self.assertTrue(any("registered again as it was" in x for x in res["left"]), res["left"])
        self.no_secret_written(res)
        self.assertFalse(self.pending())
        backups = os.path.join(self.state, "rename-backup")
        (stamp,) = os.listdir(backups)
        with open(os.path.join(backups, stamp, "mcp-registrations.json")) as f:
            self.assertTrue(all(r["changed"] is False for r in json.load(f)), "nothing for a rollback to replay")
        # a later run, with the CLI working, moves it
        self.refuse = set()
        self.run_it()
        self.assertEqual(self.claude_fb()["command"], "shepherdr-mcp")

    def test_kept_for_the_next_run_when_it_cant_be_put_back_either(self):
        self.refuse = {"new", "old"}
        res = self.run_it()
        self.assertIsNone(self.claude_fb())
        self.assertIsNone(self.codex_fb())
        self.assertTrue(any("kept in Shepherdr's state folder" in x for x in res["left"]), res["left"])
        self.no_secret_written(res)
        self.assertEqual({(r["agent"], r["name"]) for r in self.pending()},
                         {("claude", "fb"), ("claude", "loc"), ("codex", "fb")})
        self.assertTrue(any("waits to be registered again" in x for x in self.left_now()), self.left_now())
        # the next run, with the CLI working: registered behind the new tool, its env kept, the list empty
        self.refuse = set()
        res = self.run_it()
        self.assertEqual((self.claude_fb()["command"], self.claude_fb()["env"]), ("shepherdr-mcp", {"TOKEN": "s3cret-claude"}))
        self.assertEqual((self.codex_fb()["transport"]["command"], self.codex_fb()["transport"]["env"]["KEY"]),
                         ("shepherdr-mcp", "s3cret-codex"))
        self.assertEqual(self.pending(), [])
        self.assertFalse([x for x in self.left_now() if "waits" in x])
        self.no_secret_written(res)

    def test_a_run_killed_after_the_remove_leaves_it_pending(self):
        """Round 2 of the review of #733: the run dies between the remove and the add (a kill, a crash). The
        registration was on the pending list before its remove, so leftovers name it and the next run registers it
        again, behind the new tool, with its settings."""
        class Killed(Exception):
            pass

        def cli(argv, cwd=None):
            if argv[:3] == ["claude", "mcp", "add-json"] and argv[3] == "fb" and argv[-1] == "user":
                raise Killed()
            return self.cli_ok(argv, cwd)
        self.cli = cli
        with self.assertRaises(Killed):
            self.run_it()
        self.assertIsNone(self.claude_fb())
        self.assertIn(("claude", "user", None, "fb"), {rename._row_key(r) for r in self.pending()})
        self.assertTrue(any("Claude Code's MCP server fb" in x and "waits" in x for x in self.left_now()), self.left_now())
        del self.cli
        self.run_it()
        self.assertEqual((self.claude_fb()["command"], self.claude_fb()["env"]), ("shepherdr-mcp", {"TOKEN": "s3cret-claude"}))
        self.assertEqual(self.pending(), [])

    def backup_rows(self):
        rows = []
        backups = os.path.join(self.state, "rename-backup")
        for stamp in sorted(os.listdir(backups)):
            path = os.path.join(backups, stamp, "mcp-registrations.json")
            if os.path.exists(path):
                with open(path) as f:
                    rows += json.load(f)
        return rows

    def test_killed_right_after_the_remove_keeps_a_rollback_record(self):
        """Round 3 of the review of #733: the run dies just after its CLI removed the registration. It was marked
        changed before the remove, so a rollback still puts it back, also after the next run registered it again."""
        class Killed(Exception):
            pass

        def cli(argv, cwd=None):
            if argv[:4] == ["claude", "mcp", "remove", "fb"] and argv[-1] == "user":
                self.cli_ok(argv, cwd)
                raise Killed()
            return self.cli_ok(argv, cwd)
        self.cli = cli
        with self.assertRaises(Killed):
            self.run_it()
        self.assertIsNone(self.claude_fb())
        fb = lambda: [r for r in self.backup_rows() if rename._row_key(r) == ("claude", "user", None, "fb")]
        self.assertTrue(fb() and all(r["changed"] is True for r in fb()), "a rollback puts it back")
        self.assertIn(("claude", "user", None, "fb"), {rename._row_key(r) for r in self.pending()})
        del self.cli
        self.run_it()
        self.assertEqual(self.claude_fb()["command"], "shepherdr-mcp")
        self.assertEqual(self.pending(), [])
        self.assertTrue(fb()[0]["changed"] is True and json.loads(fb()[0]["put_back"][4])["command"] == "herdr-mcp",
                        "the oldest record still puts back the server from before the move")

    def test_a_remove_that_worked_but_said_it_failed(self):
        """Round 3 of the review of #733: a remove that did its work and still reported an error (a timeout). What
        is registered says it's gone, so it's moved on as removed: registered behind the new tool, or, when that and
        the way back both fail, kept pending and named by leftovers."""
        real_cli = self.cli

        def cli(argv, cwd=None):
            if argv[:3] in (["claude", "mcp", "remove"], ["codex", "mcp", "remove"]):
                real_cli(argv, cwd)
                return 1, "timed out"
            return real_cli(argv, cwd)
        self.cli = cli
        self.run_it()
        self.assertEqual(self.claude_fb()["command"], "shepherdr-mcp")
        self.assertEqual(self.codex_fb()["transport"]["command"], "shepherdr-mcp")
        self.assertEqual(self.pending(), [])
        self.assertTrue(all(r["changed"] is True for r in self.backup_rows()))

    def test_a_remove_that_worked_but_said_it_failed_and_cant_be_added(self):
        self.refuse = {"new", "old"}
        real_cli = self.cli

        def cli(argv, cwd=None):
            if argv[:3] == ["claude", "mcp", "remove"]:
                real_cli(argv, cwd)
                return 1, "timed out"
            return real_cli(argv, cwd)
        self.cli = cli
        self.run_it()
        self.assertIsNone(self.claude_fb())
        self.assertIn(("claude", "user", None, "fb"), {rename._row_key(r) for r in self.pending()})
        self.assertTrue(any("Claude Code's MCP server fb" in x and "waits" in x for x in self.left_now()))

    def test_a_local_server_named_like_a_user_one_stays_pending(self):
        """Round 2 of the review of #733: a retry matches by agent, scope, project and name, so a user-scope fb that
        is registered never drops a project's own fb that is still waiting."""
        path = os.path.join(self.home, ".claude.json")
        with open(path) as f:
            d = json.load(f)
        d["projects"][self.proj]["mcpServers"]["fb"] = {"type": "stdio", "command": "herdr-mcp", "args": ["local-fb"]}
        with open(path, "w") as f:
            json.dump(d, f)

        def cli(argv, cwd=None):
            if argv[:3] == ["claude", "mcp", "add-json"] and argv[3] == "fb" and argv[-1] == "local":
                return 1, "refused"
            return self.cli_ok(argv, cwd)
        self.cli = cli
        self.run_it()
        def local():
            with open(path) as f:
                return json.load(f)["projects"][self.proj]["mcpServers"].get("fb")
        self.assertIsNone(local())
        self.assertEqual(self.claude_fb()["command"], "shepherdr-mcp")
        self.assertIn(("claude", "local", self.proj, "fb"), {rename._row_key(r) for r in self.pending()})
        self.run_it()       # the user fb is registered now; the local one is still refused
        self.assertIn(("claude", "local", self.proj, "fb"), {rename._row_key(r) for r in self.pending()})
        del self.cli
        self.run_it()
        self.assertEqual((local()["command"], local()["args"]), ("shepherdr-mcp", ["local-fb"]))
        self.assertEqual(self.pending(), [])

    def left_now(self):
        return rename.leftovers(home=self.home, state=self.state, store=self.store, hc=fake_hc(self.terminals, []),
                                cli=self.cli)


class LabelsBackOnRollback(unittest.TestCase):
    """The review of #733: the move renames each live terminal's herdr.* labels, so a rollback to a build from
    before it lost its running workers. restore_old_labels gives them back under the old names, beside the new ones,
    and an update after that moves them again."""
    setUp, cli, run_it = Move.setUp, Move.cli, Move.run_it

    def restore(self, hc=None):
        return rename.restore_old_labels(home=self.home, state=self.state, hc=hc or fake_hc(self.terminals, self.hc_calls))

    def test_a_running_worker_keeps_its_task_label_under_both_names(self):
        self.run_it()
        t1 = next(k for k in self.terminals if k["address"] == "t1")
        self.assertNotIn("herdr.task", t1["labels"])
        self.assertEqual(self.restore(), (True, None))
        self.assertEqual((t1["labels"]["herdr.task"], t1["labels"]["herdr.role"]), ("dev-x#1", "worker"))
        self.assertEqual(t1["labels"]["shepherdr.task"], "dev-x#1")
        self.assertEqual(t1["labels"]["keep.me"], "1")
        coord = next(k for k in self.terminals if k["address"] == "t3")
        self.assertEqual(coord["labels"]["herdr.role"], "coordinator")   # one started by the new build too
        # updated again: the old names go, the new ones stay as they were
        self.run_it()
        self.assertEqual({n for n in t1["labels"] if n.startswith("herdr.")}, set())
        self.assertEqual(t1["labels"]["shepherdr.task"], "dev-x#1")

    def test_a_label_hc_refuses_says_which_terminal(self):
        self.run_it()
        real = fake_hc(self.terminals, self.hc_calls)
        refuse = lambda *a: (1, "") if a[:1] == ("label",) and a[1] == "t1" else real(*a)
        ok, why = self.restore(refuse)
        self.assertFalse(ok)
        self.assertIn("t1", why)

    def test_a_terminal_listed_but_not_read_fails_the_restore(self):
        """Round 2 of the review of #733: `hc ls` lists t1 but `hc get t1` fails. It is never taken as a terminal
        without labels: the restore fails and names it, so the rollback's health says so."""
        self.run_it()
        real = fake_hc(self.terminals, self.hc_calls)
        tries = []
        ok, why = self.restore(lambda *a: tries.append(a) or (1, "") if a[:2] == ("get", "t1") else real(*a))
        self.assertGreaterEqual(len(tries), 3, "read again before it counts as unread")
        self.assertFalse(ok)
        self.assertIn("t1", why)
        # one gone since the list (no longer listed) is nothing to find
        gone = lambda *a: (0, json.dumps({"terminals": []})) if a[:1] == ("ls",) and self.listed_once else real(*a)
        self.listed_once = False

        def hc(*a):
            if a[:1] == ("ls",):
                first, self.listed_once = not self.listed_once, True
                return real(*a) if first else gone(*a)
            return (1, "") if a[:2] == ("get", "t1") else real(*a)
        self.assertEqual(self.restore(hc), (True, None))

    def test_an_unread_terminal_with_the_list_failing_too_fails_the_restore(self):
        """Round 3 of the review of #733: `hc get t1` fails and the second `hc ls` fails too. Only a list that
        worked can say t1 is gone: the restore fails, naming it."""
        self.run_it()
        real = fake_hc(self.terminals, self.hc_calls)
        lists = []

        def hc(*a):
            if a[:1] == ("ls",):
                lists.append(a)
                return real(*a) if len(lists) == 1 else (1, "")
            return (1, "") if a[:2] == ("get", "t1") else real(*a)
        ok, why = self.restore(hc)
        self.assertFalse(ok)
        self.assertIn("t1", why)
        self.assertNotIn("herdr.task", next(k for k in self.terminals if k["address"] == "t1")["labels"])

    def test_no_core_to_read_is_no_rollback_line_passed(self):
        ok, why = self.restore(lambda *a: (1, ""))
        self.assertFalse(ok)
        self.assertIn("listed", why)

    def test_a_scratch_root_without_hc_does_nothing(self):
        self.assertEqual(rename.restore_old_labels(home=self.home, state=self.state), (True, None))


class NeverRevived(unittest.TestCase):
    """After 3.2.27 the scheduler restarted the agents of done, stopped and archived tasks with the rename note, and
    switch brought those tasks back to work. Only a task at work (Working, or Ready not yet accepted), or an
    Assistant, is restarted; the others' agents keep the stand-ins until they end."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rename-revive-")
        self.state = os.path.join(self.home, "state")
        self.store = os.path.join(self.home, "tasks")
        os.makedirs(self.store)
        os.makedirs(self.state)
        self.folder = os.path.join(self.home, "dev", "x")
        self.tasks = [{"id": 1, "state": "running"},
                      {"id": 2, "state": "done", "done_at": 1},
                      {"id": 3, "state": "running", "stopped_by": "you"},
                      {"id": 4, "state": "running", "archived": 1, "archived_by": "you"},
                      {"id": 5, "state": "ready", "accepted_at": 1},
                      {"id": 6, "state": "ready"},
                      {"id": 7, "state": "done", "archived": 1}]
        with open(os.path.join(self.store, "dev-x.json"), "w") as f:
            json.dump({"prefix": "X", "folder": self.folder, "tasks": self.tasks}, f)
        self.terminals = [{"address": f"t{t['id']}", "state": "live", "labels": {"shepherdr.task": f"dev-x#{t['id']}"},
                           "argv": ["env", f"HERDR_BROWSER_TASK=dev-x#{t['id']}", "claude"], "status": {"state": "idle"}}
                          for t in self.tasks]
        self.terminals.append({"address": "ta", "state": "live", "argv": ["env", "HERDR_TASK_X=1", "claude"],
                               "status": {"state": "idle"}, "labels": {"shepherdr.role": "coordinator"}})
        self.c = rename.Ctx(self.home, state=self.state, store=self.store, hc=fake_hc(self.terminals, []), cli=False)

    def test_at_work(self):
        self.assertTrue(rename.at_work({"state": "running"}))
        self.assertTrue(rename.at_work({"state": "ready"}))
        for t in ({"state": "done"}, {"state": "running", "stopped_by": "you"}, {"state": "running", "archived": 1},
                  {"state": "ready", "accepted_at": 1}, {"state": "todo"}, None):
            self.assertFalse(rename.at_work(t), t)

    def test_done_stopped_archived_and_accepted_tasks_are_never_restarted(self):
        from unittest import mock
        from shepherdr_task import agents, base
        switched, assistants = [], []

        def run(argv, *a, **kw):
            switched.append(argv[3])
            return subprocess.CompletedProcess(argv, 0, "", "")
        with open(os.path.join(self.state, "rename.json"), "w") as f:
            json.dump({"restart": 3, "waiting": 8}, f)
        with mock.patch.object(rename, "test_world", return_value=False), \
                mock.patch.object(rename, "Ctx", lambda *a, **kw: self.c), \
                mock.patch.object(base, "run", run), mock.patch.object(agents, "agent_running", return_value=True), \
                mock.patch.object(rename, "restart_assistant_resumed", lambda c, k, why=None: assistants.append(k["address"]) or True):
            rename.agents_pass(self.home)
        self.assertEqual(sorted(switched), ["1", "6"])   # never 2, 7 (done), 3 (stopped), 4 (archived), 5 (accepted)
        self.assertEqual(assistants, ["ta"])
        with open(os.path.join(self.store, "dev-x.json")) as f:
            self.assertEqual(json.load(f)["tasks"], self.tasks)   # their lists untouched

    def test_only_what_may_be_restarted_keeps_the_round_going(self):
        res = rename.migrate(home=self.home, state=self.state, store=self.store, hc=fake_hc(self.terminals, []),
                             cli=lambda *a, **k: (1, ""))
        self.assertEqual(res["waiting"], 8)   # every old agent keeps the stand-ins while it runs
        self.assertEqual(res["restart"], 3)   # but only these are restarted
        for t in self.tasks:
            t.update(state="done")
        with open(os.path.join(self.store, "dev-x.json"), "w") as f:
            json.dump({"prefix": "X", "folder": self.folder, "tasks": self.tasks}, f)
        self.terminals.pop()   # the Assistant restarted
        self.assertEqual(rename.migrate(home=self.home, state=self.state, store=self.store, hc=fake_hc(self.terminals, []),
                                        cli=lambda *a, **k: (1, ""))["restart"], 0)

    def test_gate_an_assistants_resumed_restart_is_read_again_right_before_its_start(self):
        """dmalis/shepherdr#754: rename's restart isn't the person's: restart.sh reads its provider stop again right
        before the start (SHEPHERDR_RESTART_GATE, its kind and log), and the reason it didn't start reaches rename's line."""
        from unittest import mock
        from shepherdr_task import revive
        log = os.path.join(self.home, "s1.jsonl")
        open(log, "w").close()
        script = self.c.p(".local", "share", rename.NEW, "service", "restart.sh")
        os.makedirs(os.path.dirname(script), exist_ok=True)
        open(script, "w").close()
        seen = {}

        def run(argv, env=None, **kw):
            seen.update(env or {})
            return subprocess.CompletedProcess(argv, 1, "", "Stopped by Claude Code's plan limit since Sun 10:01.\n")
        rec = {"kind": "claude", "session": "s1", "argv": ["claude"], "log": log}
        why = []
        with mock.patch.object(revive, "read_record", return_value=rec), mock.patch.object(rename.subprocess, "run", run):
            ok = rename.restart_assistant_resumed(self.c, {"address": "ta", "labels": {}}, why=why)
        self.assertFalse(ok)
        self.assertEqual((seen.get("SHEPHERDR_RESTART_GATE"), seen.get("SHEPHERDR_RESTART_GATE_KIND"),
                          seen.get("SHEPHERDR_RESTART_GATE_LOG")), ("1", "claude", log))
        self.assertEqual(why, ["Stopped by Claude Code's plan limit since Sun 10:01."])

    def test_an_old_journal_without_the_count_restarts_nothing(self):
        from unittest import mock
        with open(os.path.join(self.state, "rename.json"), "w") as f:
            json.dump({"waiting": 11}, f)   # 3.2.27's (or "waiting" emptied by hand)
        with mock.patch.object(rename, "test_world", return_value=False), \
                mock.patch.object(rename, "Ctx", lambda *a, **kw: self.c), \
                mock.patch.object(rename, "old_agents", side_effect=AssertionError("no round")):
            self.assertEqual(rename.agents_pass(self.home), [])


class NeverTheLiveCore(unittest.TestCase):
    def test_a_scratch_home_never_reaches_a_real_core_or_cli(self):
        """hc finds the live core by its socket whatever HOME says: a run on a throwaway home (a test, an installer
        --root) must not relabel the person's agents. Only fakes, or a throwaway session named on purpose."""
        home = tempfile.mkdtemp(prefix="rename-scratch-")
        c = rename.Ctx(home, os.path.join(home, "state"))
        self.assertFalse(c.hc_on)
        self.assertFalse(c.cli_on)
        self.assertEqual(c.hc("ls", "--json"), (1, ""))
        self.assertFalse(rename.Ctx(home, os.path.join(home, "state"), session="shepherdr").hc_on)
        self.assertTrue(rename.Ctx(home, os.path.join(home, "state"), session="try-1").hc_on)
        self.assertTrue(callable(rename.Ctx(home, os.path.join(home, "state"), hc=lambda *a: (0, "")).hc_on))
        self.assertIsNone(rename.ensure(home))   # a test's world (home_guard): nothing at all


class OldLogs(unittest.TestCase):
    def test_old_session_logs_still_read(self):
        """An agent's own log from before the rename can't be rewritten: the chat reads its old tags and commands as today's."""
        js = ("import { modernNames } from './core/legacy-names.js';"
              "console.log(modernNames('<herdr-news task=\"a\">x</herdr-news> herdr-task reply 7 hi herdr-core'))")
        r = subprocess.run(["node", "--input-type=module", "-e", js], cwd=ROOT, stdout=subprocess.PIPE, universal_newlines=True)
        if r.returncode != 0:
            self.skipTest("no node")
        self.assertEqual(r.stdout.strip(), '<shepherdr-news task="a">x</shepherdr-news> shepherdr-task reply 7 hi herdr-core')


class RestartOnce(unittest.TestCase):
    """SHEP-569: after 3.2.27 the same old tasks were restarted every round (~30 s) and their agents seemed to exit at
    once: NOTE names the old tools, so the agent restarted with it as its first message looked started before."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rename-once-")
        self.state = os.path.join(self.home, ".local", "state", "shepherdr")
        os.makedirs(self.state)
        with open(os.path.join(self.state, "rename.json"), "w") as f:
            json.dump({"waiting": 2, "restart": 2, "left": []}, f)

    def agent(self, words, key="dev-demo#3"):
        return {"address": "t1", "state": "live", "status": {"state": "idle"}, "labels": {"shepherdr.task": key},
                "argv": ["codex", "-c", "x", words]}

    def test_the_note_alone_is_not_started_before(self):
        self.assertTrue(rename.started_before(self.agent("run herdr-task ready X")))
        self.assertFalse(rename.started_before(self.agent("You are taking over the task. " + rename.NOTE)))
        self.assertTrue(rename.started_before(self.agent(rename.NOTE + " then herdr-task ready X")))
        # a takeover's prompt quotes the task's old brief: prose, not what the agent runs
        self.assertFalse(rename.started_before(self.agent("You are taking over the task.\n- run herdr-task ready X\n" + rename.NOTE)))
        # an old hook command (one line, with spaces) still counts
        self.assertTrue(rename.started_before(self.agent('hooks.PermissionRequest=[{command="/b/herdr-task _allow --command /b/herdr-task"}]')))

    def test_each_task_is_restarted_once_even_when_it_fails(self):
        from unittest import mock
        from shepherdr_task import agents, base, revive
        old = [self.agent("run herdr-task ready X")]
        runs = []

        def run(argv, *a, **k):
            runs.append(argv)
            return subprocess.CompletedProcess(argv, 1, "", "its agent exited at start")
        with mock.patch.object(rename, "test_world", lambda *a: False), \
                mock.patch.object(rename, "old_agents", lambda c, *a: old), \
                mock.patch.object(rename, "_task_ref", lambda c, key: ("3", "/scratch/demo")), \
                mock.patch.object(agents, "agent_running", lambda k: True), \
                mock.patch.object(revive, "is_assistant", lambda k: False), \
                mock.patch.object(base, "run", run):
            first = rename.agents_pass(self.home)
            again = rename.agents_pass(self.home)
        self.assertEqual(len(runs), 1)
        self.assertIn("not restarted", first[0])
        self.assertEqual(again, [])
        with open(os.path.join(self.state, "rename.json")) as f:
            self.assertEqual(json.load(f)["tried"], ["dev-demo#3"])
        with open(os.path.join(self.state, "rename.log")) as f:
            self.assertEqual(f.read().count("dev-demo#3"), 1)


if __name__ == "__main__":
    unittest.main()
