"""Helpers the shepherdr-task test files share (layer 3b): what used to sit among the classes of test_shepherdr_task.py."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import re
import sys
import tempfile
import time
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)


def unmarked(text):
    """text without the mark Herdr puts on each line of its own notices (ask_closed.MARK, dmalis/shepherdr#653): its
    words as they were. Marked text only: None when a line of it carries no mark."""
    import re
    lines = [re.match(r'^(.*?) <shepherdr-notice h="[0-9a-f]{12}" n="[0-9a-f]{16}"/>$', x) for x in str(text).split("\n")]
    return "\n".join(m.group(1) for m in lines) if all(lines) else None


def home_round(home, machines_mod, world, here, store, cfg=None, at=None, down=()):
    """One home round (home_pass) as machine `here` of a fake `world` runs it: {name: {core, window,
    links (names it reads), linked_by, space, assistant, news, health}}. hc, herdr-app and the
    other machines are never reached: their reports come from the world (`down`: not answering).
    Returns [(to, line)] it sent. Also used for #1029's before/after proof."""
    from unittest import mock
    me = world[here]
    sent = []

    def report(name, since, news_only):
        w = world[name]
        out = {"home": "/home/" + name, "at": 0, "space": w["space"], "assistant": w["assistant"], "core": w["core"],
               "core_name": name, "overview": w["window"], "links": sorted(world[n]["core"] for n in w["links"]),
               "linked_by": w["linked_by"]}
        if since is not None:
            out["news"] = [dict(x, at=since + 1) for x in w.get("news") or []]
        if not news_only:
            out.update(health=w["health"], top={}, stuck=[], worktrees=[])
        if "stale_links" in w:
            out["stale_links"] = w["stale_links"]
        return out

    def remote(m, candidates, since, news_only, timeout=40):
        if m in down:
            raise home.Fail("timed out")
        return report(m, since, news_only)

    spaces = [{"id": (n + "/" if n != here else "") + world[n]["space"], "machine": None if n == here else n,
               "name": "~", "folder": "/home/" + n} for n in world]
    ls = mock.Mock(returncode=0, stdout=json.dumps({"spaces": spaces}))
    patches = [mock.patch.object(home, "HOME_STATE", os.path.join(store, ".home-" + here + ".json")),
               mock.patch.object(home, "main_here", lambda: me["window"]),
               mock.patch.object(home, "read_settings", lambda: cfg or {}),
               mock.patch.object(home, "run", lambda *a, **k: ls),
               mock.patch.object(home, "local_report", lambda c, since=None, news_only=False: report(here, since, news_only)),
               mock.patch.object(home, "remote_report", remote),
               mock.patch.object(home, "deliver", lambda to, lines, quiet=None, idle_only=False: sent.extend((to, l) for l in lines) or True),
               mock.patch.object(machines_mod, "connected_machines",
                                 lambda: [{"name": n, "id": world[n]["core"], "state": "connected"} for n in me["links"]])]
    if at is not None:
        patches.append(mock.patch.object(home, "now", lambda: at))
    for p in patches:
        p.start()
    try:
        home.home_pass({}, force=True)
    finally:
        for p in patches:
            p.stop()
    return sent


def home_world(mini_links_laptop=True):
    """Two Macs with a window each: the laptop links to the mini (the hub, which the VM links to as
    well); the mini links back unless told not to. Each has one task's news and a full disk."""
    disk = {"cpu": 5, "load": 0.1, "cores": 8, "memory": 20, "disk": 97, "disks": []}
    news = lambda task: [{"to": "t9", "space": "sp-shop", "folder": "~/shop",
                          "lines": [f'<shepherdr-news task="{task}" event="needs-you">{task} needs you</shepherdr-news>']}]
    return {"mini": {"core": "c-mini", "window": True, "links": ["laptop"] if mini_links_laptop else [], "linked_by": 2,
                     "space": "sp1", "assistant": "t1", "news": news("SHOP-1"), "health": disk},
            "laptop": {"core": "c-laptop", "window": True, "links": ["mini"], "linked_by": 1 if mini_links_laptop else 0,
                       "space": "sp2", "assistant": "t2", "news": news("SHOP-2"), "health": disk}}


class PrLooks(unittest.TestCase):
    """A Ready task's pull request as the tick sees it. A fake gh (what SHEPHERDR_TASK_GH points shepherdr-task at:
    github.GH here, its store a throwaway) answers each look (gh_script())."""

    def gh_script(self):
        return ("#!/usr/bin/env python3\nimport json, sys\n"
                f"open({self.gh_log!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                "if sys.argv[1:3] == ['pr', 'view']:\n"
                f"    print(open({os.path.join(self.dir, 'view.json')!r}).read())\n"
                "elif sys.argv[1] == 'api':\n    print('[]')\n")

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.agents as agents
        from cmdspace import commands
        import shepherdr_task.ghnews as ghnews
        import shepherdr_task.github as github
        import shepherdr_task.news as news
        import shepherdr_task.tick as tick
        self.agents, self.commands, self.ghnews, self.news, self.tick = agents, commands, ghnews, news, tick
        self.dir = tempfile.mkdtemp()
        self.gh_log = os.path.join(self.dir, "gh.log")
        gh = os.path.join(self.dir, "gh")
        with open(gh, "w") as f:
            f.write(self.gh_script())
        os.chmod(gh, 0o755)
        self.clock = [50_000_000]
        self.live = [{"address": "t1", "agent": "claude", "status": {"state": "idle"}, "turn": 6, "status_ms": 1,
                      "labels": {"shepherdr.role": "worker"}}]
        self.sent = []
        self.store = Store([])
        for mod, name, value in ((github, "GH", gh), (github, "STORE", self.dir),
                                 (tick, "now", lambda: self.clock[0]), (agents, "now", lambda: self.clock[0]),
                                 (github, "now", lambda: self.clock[0]), (ghnews, "now", lambda: self.clock[0]),
                                 (commands, "now", lambda: self.clock[0]),
                                 (commands, "live_agents", lambda key: self.live), (commands, "detail", lambda k: k),
                                 (tick, "live_agents", lambda key: self.live), (tick, "detail", lambda k: k),
                                 (ghnews, "news_send", lambda to, text: self.sent.append((to, text)) or True)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def said_ready(self, **more):
        """A task its agent just said ready for: its pull request opened (as finalize leaves it)."""
        t = {"id": 9, "title": "Login", "state": "running", "space": "sp1", "agents": [], "mode": "worktree",
             "worktree": self.dir, "branch": "b", "set": {"merge": "ask"}, **more}
        t.setdefault("set", {}).setdefault("proof", "off")  # SD-576: not about Proof (on, none yet: it holds)
        self.store.data["tasks"] = [t]
        opened = {"number": 41, "url": "https://github.com/o/r/pull/41", "repo": "o/r"}
        with unittest.mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                unittest.mock.patch.object(self.commands, "pr_open", lambda s, t, repo, summary=None: t.setdefault("pr", dict(opened))):
            msg = self.commands.finalize(self.store, t)
        self.assertIn("shows Working until its checks pass", msg)
        return t

    def github_says(self, mergeable="MERGEABLE", checks=()):
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump({"state": "OPEN", "mergeable": mergeable, "headRefOid": "abc", "statusCheckRollup": list(checks)}, f)

    def look(self, t, after=60_000):
        """A tick's look at the task, after this long; (status, needs, why) and the news event then."""
        self.clock[0] += after
        t["pr"]["checked"] = 0
        self.tick.facts(self.store, t, {"attention": []})
        v = {**dict(zip(("status", "needs", "why"), self.agents.task_status(t, self.live))), "own_work": False}
        with unittest.mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): v):
            event = self.news.news_state(self.store, t, self.live)[1]
        return v["status"], v["why"], event


class Store:
    """Enough of shepherdr_task.store.Store for the commands, in memory."""
    def __init__(self, tasks):
        self.data, self.loc, self.dirty, self.write = {"tasks": tasks}, {"folder": "/f", "kind": "repo", "name": "f"}, False, True
        self.prefix, self.slug = "SHEP", "f"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def save(self):
        """A save in the middle of a command (begin()'s launch claim, layer 5): kept in memory, nothing to confirm."""
        self.dirty = False

    def find(self, ref):
        return next(t for t in self.data["tasks"] if t["id"] == int(str(ref).split("-")[-1]))

    def ref(self, t):
        return f"SHEP-{t['id']}"

    def name(self, t):
        return '"' + " ".join(str(t.get("title") or "").split()) + '"'

    def key(self, t):
        return f"f#{t['id']}"


class SpaceCores:
    """dmalis/shepherdr#563: herdr-core's API as space_check reads it (its one seam, space_check.rpc), for this machine
    and the machines it links, each by its herdr-core id. Made with this machine serving Shepherdr and its list holding
    the live space sp1 "Shop". On a tree without space_check (a before-check of main) nothing is patched."""

    def __init__(self, test, me="C-mini", name="mini"):
        self.test, self.me, self.names = test, me, {me: name}
        self.cores, self.links, self.calls, self.hooks = {me: {}}, {}, [], []
        self.serve(me)
        try:
            import shepherdr_task.space_check as sc
        except ImportError:
            return
        p = test.mock.patch.object(sc, "rpc", self)
        p.start()
        test.addCleanup(p.stop)

    def link(self, name, cid, state="connected", own_name=None):
        self.links[name] = {"id": cid, "state": state}
        self.cores.setdefault(cid, {})
        self.names[cid] = own_name or name
        return self

    def serve(self, host, spaces=None, archived=None, names=None, imported=None):
        """`host` serves: every core's record names it, and it has a fresh node record (its names for the machines it
        links) and the shared document (its spaces, the ones archived, the machines whose spaces it carried over)."""
        self.host = host
        for docs in self.cores.values():
            docs["shepherdr.host"] = {"id": host, "at": 1000, "by": host, "unproven": None}
        self.cores[host]["shepherdr.node"] = {"id": host, "serving": True, "at": "now", "links": names or {}}
        self.cores[host]["shepherdr"] = {"spaces": [{"id": "sp1", "name": "Shop", "folder": "/x", "machine": None}] if spaces is None else spaces,
                                         "spaces-chat": {"archived": archived or []},
                                         **({"spaces.imported": imported} if imported is not None else {})}
        return self

    @property
    def doc(self):
        return self.cores[self.host]["shepherdr"]

    @property
    def archived(self):
        return self.doc["spaces-chat"]["archived"]

    @archived.setter
    def archived(self, ids):
        self.doc["spaces-chat"]["archived"] = list(ids)

    def now(self):
        c = getattr(self.test, "clock", None)
        return c if c is not None else int(time.time() * 1000)

    def __call__(self, calls):
        import copy
        out = []
        for m, p in calls:
            self.calls.append((m, dict(p)))
            for h in list(self.hooks):
                h(m, p)
            if m == "server.status":
                out.append({"core": {"id": self.me, "name": self.names[self.me]}})
            elif m == "machine.list":
                out.append({"machines": [{"name": n, **v} for n, v in self.links.items()]})
            elif m == "doc.get":
                on, docs = p.get("on"), self.cores[self.me]
                if on:
                    lk = self.links.get(on)
                    if not lk or lk["state"] != "connected":
                        out.append({"error": {"message": "unavailable", "data": {"kind": "unavailable"}}})
                        continue
                    docs = self.cores.get(lk["id"]) or {}
                v = copy.deepcopy(docs.get(p["name"]))
                if isinstance(v, dict) and v.get("at") == "now":
                    v["at"] = self.now()
                out.append({"value": v, "version": 1 if v is not None else 0})
            else:
                out.append({"error": {"message": f"not faked: {m}"}})
        return out


# dmalis/shepherdr#212: the screens two reviewers of one task really stopped on (Codex 0.172.0, Claude Code 2.1.332), as
# `hc read` showed them; herdr-core reported no status for either.
CODEX_TRUST_SCREEN = """
  Folder access

  /home/me/.local/share/shepherdr/worktrees/agents/task-guard

  Note: You’re in a subdirectory of a Git project. Trusting will apply to the repository root:
  /home/me/agents

  Trust this folder? Codex can read, edit, and run files here, subject to your permission settings. Folder settings can
  run code automatically, even without a model request. Continue only if you
  trust these files. Your trust decision will be saved.

› 1. Trust and continue
  2. Back to Agent Command Center

  enter continue · esc back
"""


CLAUDE_ADD_DIR_SCREEN = """
────────────────────────────────────────────────────────────────────────────────
 Adding a new directory:

 /home/me/.config/herdr-core/templates

 This session hasn't worked here before. Is this a directory you created or one you trust?

 Claude Code'll be able to read, edit, and execute files here. Its skills, commands, and agents load and can run
 commands, and so can the git settings of its repository. Your answer holds for this session.

 ❯ No, exit
   Yes, add it

 Enter to confirm · Esc to cancel
"""


# A fake hc for Urgent's real CLI runs: every call logged (calls.log beside it), `get` answers from terminals.json.
URGENT_HC = r'''#!/usr/bin/env python3
import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
try:
    with open(os.path.join(d, "terminals.json")) as f:
        terms = json.load(f)
except (OSError, ValueError):
    terms = {}
a = [x for x in sys.argv[1:] if x != "--json"]
if a[:1] == ["get"]:
    t = terms.get(a[1])
    if not t:
        sys.exit(1)
    print(json.dumps(t))
elif a[:1] == ["ls"]:
    print(json.dumps({"terminals": []}))
elif a[:1] in (["exec"], ["run"], ["send"], ["file"]):
    sys.exit(1)  # nothing is ever sent anywhere: a test that gets here fails on the log
else:
    print("{}")
'''


# A fake hc for wait-for's real CLI runs: `get` answers a live terminal, `wait` answers wait.json (after its "after"
# seconds, when it holds that), or sleeps when it holds {"sleep": s} (a reviewer still at work; "asked": the --timeout
# it was given); every call is logged in calls.log beside it.
WAIT_HC = r'''#!/usr/bin/env python3
import json, os, sys, time
d = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
a = [x for x in sys.argv[1:] if x != "--json"]
if a[:1] == ["get"]:
    if os.path.exists(os.path.join(d, "get.slow")):
        time.sleep(60)
    print(json.dumps({"address": "t2", "name": a[1], "state": "live", "turn": 0}))
elif a[:1] == ["wait"]:
    with open(os.path.join(d, "wait.json")) as f:
        res = json.load(f)
    time.sleep(res.pop("after", 0))
    if "sleep" in res:
        time.sleep(float(a[a.index("--timeout") + 1]) if res["sleep"] == "asked" else res["sleep"])
        res = {"ended": False, "reason": "timeout", "status": "working", "turn": 0, "terminal": "t2"}
    print(json.dumps(res))
elif a[:1] == ["read"]:
    print(json.dumps({"text": "> "}))
else:
    sys.exit(1)
'''
