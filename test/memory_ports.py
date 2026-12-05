"""The in-memory adapters of the ports (layer 3b, docs/specs/layers/3b-split-and-ports.md, 6; the task store's, layer
5): herdr-core, GitHub and the task lists as data.
A rebuilt module's tests are tables over these, never a patch of hc or gh. They keep the rules a module must meet:
herdr-core refuses a document written at a stale version, cuts an exec's output at 8 MiB and says `truncated` (the
must-keep of #820), lists no finished terminal unless asked, and never types into a blocked program; GitHub merges
only the head it was asked about and can answer that its request limit ran out."""

import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods", "tasks", "bin"))
from shepherdr_task import base, github_port  # noqa: E402  (its rule for a status that is only background work: the same one both adapters give)

CAP = 8 * 1024 * 1024        # herdr-core's cut of an exec's output
DOC_MAX = 1024 * 1024        # herdr-core's cap on one document


class MemoryCore:
    """herdr-core in memory: HcCore's interface (mods/tasks/bin/shepherdr_task/herdr_core_port.py)."""

    def __init__(self, terminals=(), machines=(), execs=None):
        self.records = {}      # address -> record, in hc's shape (a finished one: state "finished")
        self.screens = {}      # address -> screen text
        self.inbox = {}        # address -> what was sent to it
        self.docs = {}         # (name, machine) -> {value, version}
        self.machine_rows = [dict(m) for m in machines]
        self.execs = dict(execs or {})   # (machine, argv...) -> (code, stdout bytes)
        self.down = False      # herdr-core doesn't answer its API (hc connect fails)
        self.log, self.cut = [], False   # the changes events() replays; cut: some were never sent
        for k in terminals:
            self.add(**k)

    def add(self, address, status="idle", labels=None, finished=False, screen="", name=None, **more):
        self.records[address] = {"address": address, "name": name, "state": "finished" if finished else "live",
                                 "status": {"state": status} if isinstance(status, str) else dict(status),
                                 "labels": dict(labels or {}), **more}
        self.screens[address] = screen
        self.inbox.setdefault(address, [])
        self.log.append({"type": "created", "terminal": address})

    def _find(self, ref):
        return next((k for k in self.records.values() if ref in (k["address"], k.get("name"))), None)

    def terminals(self, all=False):
        return [base.rest_record(copy.deepcopy(k)) for k in self.records.values() if all or k["state"] != "finished"]

    def terminal(self, ref):
        k = self._find(ref)
        return base.rest_record(copy.deepcopy(k)) if k else None

    def status(self, ref):
        return (self.terminal(ref) or {}).get("status")

    def label(self, ref, labels):
        k = self._find(ref)
        if not k:
            return False
        for key, v in labels.items():
            k["labels"].pop(key, None) if v is None else k["labels"].__setitem__(key, str(v))
        self.log.append({"type": "labels", "terminal": k["address"], "data": {"labels": dict(k["labels"])}})
        return True

    def send(self, ref, text):
        k = self._find(ref)
        if not k or k["state"] == "finished" or k["status"]["state"] == "blocked":
            return False
        self.inbox[k["address"]].append(text)
        self.log.append({"type": "sent", "terminal": k["address"], "data": {"text": text}})
        return True

    def kill(self, ref):
        k = self._find(ref)
        if not k or k["state"] == "finished":
            return False
        k["state"] = "finished"
        self.log.append({"type": "finished", "terminal": k["address"]})
        return True

    def events(self, terminal=None):
        """Each change since the log began, in order: `missed` first where the log was cut (forget())."""
        if self.cut:
            yield {"type": "missed"}
        for e in list(self.log):
            if terminal is None or e.get("terminal") == terminal:
                yield copy.deepcopy(e)

    def forget(self, n):
        """The first n changes were never sent (a gap in the stream): what events() says first."""
        del self.log[:n]
        self.cut = True

    def doc_get(self, name, on=None):
        d = None if self.down else self.docs.get((name, on))
        return copy.deepcopy(d) if d else None

    def doc_set(self, name, value, version, on=None):
        if self.down:
            return {"error": {"kind": "unreachable", "message": "herdr-core didn't answer"}}
        have = self.docs.get((name, on)) or {"value": None, "version": 0}
        if version != have["version"]:
            return {"error": {"kind": "stale", "message": f"{name} is at version {have['version']}"}}
        if len(repr(value)) > DOC_MAX:
            return {"error": {"kind": "too_large", "message": f"{name} is over {DOC_MAX} bytes"}}
        self.docs[(name, on)] = {"value": copy.deepcopy(value), "version": version + 1}
        self.log.append({"type": "doc", "data": {"name": name, "version": version + 1}})
        return {"version": version + 1}

    def machines(self):
        return [] if self.down else [dict(m) for m in self.machine_rows]

    def exec(self, argv, on=None, timeout=60):
        got = None if self.down else self.execs.get((on, *argv))
        if got is None:
            return None
        code, out = got
        return {"code": code, "stdout": out[:CAP].decode(errors="replace"), "stderr": "", "truncated": len(out) > CAP}


class MemoryForge:
    """GitHub in memory: GhCli's interface (mods/tasks/bin/shepherdr_task/github_port.py), its answers in the shapes it
    gives: a pull request as `gh pr view --json` has it (its statusCheckRollup, headRefOid, baseRefName, state ...)."""

    LIMIT = "HTTP 429: API rate limit exceeded"

    def __init__(self, prs=(), checks=None, bases=None, tips=None, parents=None):
        self.pull = {(p["repo"], p["number"]): {k: v for k, v in p.items() if k != "repo"} for p in prs}
        self.check_rows = dict(checks or {})   # (repo, sha) -> (rows, whole)
        self.base_reads = dict(bases or {})    # (repo, branch) -> {commits, required, seen_ci}
        self.tips = dict(tips or {})           # (repo, branch) -> the branch's newest commit; a merge moves it
        self.parents = dict(parents or {})     # sha -> its parents' shas: what a commit has in its history
        self.trees = {}                        # sha -> its tree's sha (else "tree-of-<sha>")
        self.queues = set()                    # (repo, branch): lands through GitHub's merge queue
        self.limited = False                   # GitHub's request limit is out: nothing answers
        self.merges = []                       # what was merged: (repo, number, head, method, author_email)

    def pr_view(self, repo, number):
        p = None if self.limited else self.pull.get((repo, number))
        return copy.deepcopy(p)

    def pr_for_push(self, repo, head, number=None, base=None):
        if self.limited:
            return None
        p = self.pull.get((repo, number))
        if not p or p.get("state") != "OPEN":
            p = next((p for (r, _), p in self.pull.items() if r == repo and p.get("state") == "OPEN" and p.get("headRefName") == head
                      and not p.get("isCrossRepository") and (not base or p.get("baseRefName") == base)), None)
        return {k: p.get(k) for k in ("title", "headRefName", "baseRefName")} if p else {}

    def checks(self, repo, sha):
        rows, whole = (self.check_rows.get((repo, sha)) or ([], False)) if not self.limited else ([], False)
        return {"rows": copy.deepcopy(rows), "whole": whole, "limited": self.limited}

    def merge(self, repo, number, head, author_email, method="--squash", base=None):
        p = self.pull.get((repo, number))
        if self.limited:
            return False, self.LIMIT
        if not p or p.get("state") != "OPEN":
            return False, "pull request is not open"
        if base and p.get("baseRefName") != base:
            return False, github_port.MOVED + str(p.get("baseRefName"))
        if p.get("headRefOid") != head:
            return False, "Head branch was modified. Review the changes and try the merge again."
        p["state"] = "MERGED"
        self.merges.append((repo, number, head, method, author_email))
        into = (repo, p.get("baseRefName") or "main")
        if into in self.tips:   # a squash: one new commit on the base, its only parent the base's last one
            self.parents[f"merge-{len(self.merges)}"], self.tips[into] = [self.tips[into]], f"merge-{len(self.merges)}"
        return True, ""

    def merged(self, repo, numbers):
        if self.limited:
            return None
        got = {n: self.pull.get((repo, n)) for n in numbers}
        return {n: {k: copy.deepcopy(p.get(k)) for k in ("mergedAt", "headRefOid", "mergeCommit")}
                for n, p in got.items() if p and p.get("state") == "MERGED"}

    def base(self, repo, branch):
        return None if self.limited else copy.deepcopy(self.base_reads.get((repo, branch)))

    def tip(self, repo, branch):
        return None if self.limited else self.tips.get((repo, branch))

    def has_queue(self, repo, branch):
        return None if self.limited else (repo, branch) in self.queues

    def commit(self, repo, sha):
        if self.limited or sha not in self.parents:
            return None
        return {"parents": list(self.parents[sha]), "tree": self.trees.get(sha, f"tree-of-{sha}")}

    def contains(self, repo, head, sha):
        if self.limited or head not in self.parents:
            return None
        seen, todo = set(), [head]
        while todo:
            c = todo.pop()
            if c == sha:
                return True
            seen.add(c)
            todo += [p for p in self.parents.get(c, []) if p not in seen]
        return False


class MemoryLists:
    """The task store's storage in memory (layer 5, docs/specs/layers/5-the-task-store.md): task_store.JsonFiles's
    interface. It keeps the rules the real one keeps: a change is saved whole or not at all, a list another writer
    holds refuses a change (`busy`), and a save can fail (`fail_save`), leaving the list as it was."""

    def __init__(self, lists=()):
        self.data = {d["prefix"]: copy.deepcopy(d) for d in lists}
        self.out = {}            # prefix -> {number: task} set aside in that list's archive (the live list wins)
        self.busy = set()        # prefixes whose lock another writer holds
        self.fail_save = False   # the next saves fail before the list is replaced
        self.saves = 0

    def _aside(self, key, d):
        live = {t.get("id") for t in d["tasks"]}
        return [copy.deepcopy(t) for n, t in self.out.get(key, {}).items() if n not in live]

    def lists(self, archived=False):
        return [dict(copy.deepcopy(d), tasks=copy.deepcopy(d["tasks"]) + (self._aside(k, d) if archived else []))
                for k, d in self.data.items()]

    def edit(self, prefix, fn, wait=None, bring=None):
        from shepherdr_task import durable, store
        key = next((k for k, d in self.data.items() if (d.get("prefix") or store.auto_prefix(os.path.basename(d["folder"])))
                    == prefix), None)
        if key is None:
            raise base.Fail(f"No task list here has the key {prefix}.")
        if key in self.busy:
            raise store.Busy(f"Not saved: busy, try again. The task list {prefix} is busy.")
        work = copy.deepcopy(self.data[key])
        if bring is not None:
            work["tasks"] += [t for t in self._aside(key, work) if t["id"] == bring]
        out = fn(work)
        if self.fail_save:
            raise durable.NotSaved(f"Not saved: the task list {prefix} couldn't be written.")
        self.data[key] = work
        self.saves += 1
        return out


class MemoryNeeds:
    """The Needs rows' storage in memory (layer 7, docs/specs/layers/7-alerts-then-the-outbox.md): need_rows.NeedsFile's
    interface. It keeps the real one's rules: a change is saved whole or not at all, and a save can fail (`fail_save`),
    leaving the rows as they were."""

    def __init__(self):
        self.data = {"v": 1, "needs": []}
        self.fail_save = False
        self.saves = 0

    def load(self):
        return copy.deepcopy(self.data)

    def edit(self, fn, wait=None):
        from shepherdr_task import durable
        work = copy.deepcopy(self.data)
        out = fn(work)
        if out is None:   # it changed nothing: nothing saved
            return None
        if self.fail_save:
            raise durable.NotSaved("Not saved: the alerts file couldn't be written.")
        self.data = work
        self.saves += 1
        return out


class MemoryConversations:
    """The conversation store in memory (layer 7, docs/specs/layers/7-alerts-then-the-outbox.md, part 2):
    outbox.DbFile's interface over the same schema, migrated by the same migrator, in an in-memory database. It keeps the
    real one's rules: a write is one transaction, committed whole or not at all, and a commit can fail (`fail_commit`),
    keeping nothing."""

    def __init__(self):
        import sqlite3
        from shepherdr_task import outbox
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.execute("pragma foreign_keys = on")
        outbox.migrate(self.db)
        self.fail_commit = False
        self.commits = 0

    def reading(self):
        import contextlib
        return contextlib.nullcontext(self.db)

    def transaction(self, fn):
        import sqlite3
        from shepherdr_task import outbox
        self.db.execute("begin immediate")
        try:
            out = fn(self.db)
            if self.fail_commit:
                raise sqlite3.OperationalError("disk I/O error")
            self.db.execute("commit")
        except sqlite3.Error as e:
            self.db.execute("rollback")
            raise outbox.NotSaved(f"Not saved: the message store couldn't be written ({e}). Nothing was written.")
        except BaseException:
            self.db.execute("rollback")
            raise
        self.commits += 1
        return out
