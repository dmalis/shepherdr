"""The in-memory adapters of the two ports (layer 3b, docs/specs/layers/3b-split-and-ports.md, 6): herdr-core and GitHub as data.
A rebuilt module's tests are tables over these, never a patch of hc or gh. They keep the rules a module must meet:
herdr-core refuses a document written at a stale version, cuts an exec's output at 8 MiB and says `truncated` (the
must-keep of #820), lists no finished terminal unless asked, and never types into a blocked program; GitHub merges
only the head it was asked about and can answer that its request limit ran out."""

import copy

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
        self.log = []          # the changes events() replays after its snapshot
        for k in terminals:
            self.add(**k)

    def add(self, address, status="idle", labels=None, finished=False, screen="", name=None, **more):
        self.records[address] = {"address": address, "name": name, "state": "finished" if finished else "live",
                                 "status": {"state": status} if isinstance(status, str) else dict(status),
                                 "labels": dict(labels or {}), **more}
        self.screens[address] = screen
        self.inbox.setdefault(address, [])
        self.log.append({"event": "added", "address": address})

    def _find(self, ref):
        return next((k for k in self.records.values() if ref in (k["address"], k.get("name"))), None)

    def terminals(self, all=False):
        return [copy.deepcopy(k) for k in self.records.values() if all or k["state"] != "finished"]

    def terminal(self, ref):
        k = self._find(ref)
        return copy.deepcopy(k) if k else None

    def status(self, ref):
        return (self.terminal(ref) or {}).get("status")

    def label(self, ref, labels):
        k = self._find(ref)
        if not k:
            return False
        for key, v in labels.items():
            k["labels"].pop(key, None) if v is None else k["labels"].__setitem__(key, str(v))
        self.log.append({"event": "labels", "address": k["address"], "labels": dict(k["labels"])})
        return True

    def send(self, ref, text):
        k = self._find(ref)
        if not k or k["state"] == "finished" or k["status"]["state"] == "blocked":
            return False
        self.inbox[k["address"]].append(text)
        self.log.append({"event": "sent", "address": k["address"], "text": text})
        return True

    def read(self, ref, lines=0):
        k = self._find(ref)
        return None if not k else self.screens.get(k["address"], "")

    def kill(self, ref):
        k = self._find(ref)
        if not k or k["state"] == "finished":
            return False
        k["state"] = "finished"
        self.log.append({"event": "ended", "address": k["address"]})
        return True

    def events(self, terminal=None):
        """A snapshot of the live terminals, then each change since (this adapter's events end where the log does)."""
        yield {"event": "snapshot", "terminals": self.terminals()}
        for e in list(self.log):
            if terminal is None or e.get("address") == terminal:
                yield dict(e)

    def doc_get(self, name, on=None):
        d = self.docs.get((name, on))
        return dict(d) if d else None

    def doc_set(self, name, value, version, on=None):
        have = self.docs.get((name, on)) or {"value": None, "version": 0}
        if version != have["version"]:
            return {"error": {"kind": "stale", "message": f"{name} is at version {have['version']}"}}
        if len(repr(value)) > DOC_MAX:
            return {"error": {"kind": "too_large", "message": f"{name} is over {DOC_MAX} bytes"}}
        self.docs[(name, on)] = {"value": copy.deepcopy(value), "version": version + 1}
        self.log.append({"event": "doc", "name": name, "version": version + 1})
        return {"version": version + 1}

    def machines(self):
        return [dict(m) for m in self.machine_rows]

    def exec(self, argv, on=None, timeout=60):
        got = self.execs.get((on, *argv))
        if got is None:
            return None
        code, out = got
        return {"code": code, "stdout": out[:CAP].decode(errors="replace"), "stderr": "", "truncated": len(out) > CAP}


class MemoryForge:
    """GitHub in memory: GhCli's interface (mods/tasks/bin/shepherdr_task/github_port.py). Pull requests are dicts the way
    `gh pr view --json` gives them: number, state, headRefName, headRefOid, baseRefName, url."""

    def __init__(self, prs=(), checks=None, branches=None):
        self.pull = {}                                  # (repo, number) -> pull request
        for p in prs:
            self.pull[(p["repo"], p["number"])] = {k: v for k, v in p.items() if k != "repo"}
        self.check_rows = dict(checks or {})            # (repo, sha) -> [{name, status, conclusion}]
        self.branch_tips = dict(branches or {})         # (repo, branch) -> sha
        self.limited = False                            # GitHub's request limit ran out: every call answers nothing
        self.merges = []                                # what was merged: (repo, number, head, method)

    def _of(self, repo, ref):
        return next((p for (r, n), p in self.pull.items() if r == repo and ref in (n, str(n), p.get("headRefName"))), None)

    def pr_view(self, repo, ref, fields):
        p = None if self.limited else self._of(repo, ref)
        return None if p is None else {k: p.get(k) for k in fields.split(",")}

    def prs(self, repo, head=None, state="open", fields="number,url,state,headRefName,headRefOid,baseRefName"):
        if self.limited:
            return None
        return [{k: p.get(k) for k in fields.split(",")} for (r, _), p in self.pull.items()
                if r == repo and p.get("state", "OPEN").lower() == state and head in (None, p.get("headRefName"))]

    def checks(self, repo, sha):
        return None if self.limited else [dict(c) for c in self.check_rows.get((repo, sha), [])]

    def merge(self, repo, number, head, method="--squash"):
        p = self.pull.get((repo, number))
        if self.limited:
            return False, "GitHub's request limit ran out"
        if not p or p.get("state", "OPEN") != "OPEN":
            return False, "the pull request isn't open"
        if p.get("headRefOid") != head:
            return False, "the head commit moved: GitHub merges only the one it was asked about"
        p["state"] = "MERGED"
        self.merges.append((repo, number, head, method))
        return True, ""

    def base(self, repo, branch):
        from shepherdr_task.github_port import check_state
        sha = self.branch_tips.get((repo, branch))
        found = self.checks(repo, sha) if sha else None
        return None if found is None else {"sha": sha, "state": check_state(found)}
