"""Triage, phase 2 (dmalis/shepherdr#235, docs/specs/issue-loop.md): file and score, at Score only, on a throwaway repo.

The tests the spec names: nothing is posted twice; the destination fails closed; another space's field makes a draft
wait; the scorer can't add `ready`; no CLI records the app's yes; the pause and the plugin switch stop everything; a
failed check alerts and starts no run. Then the privacy check, the pace, the fingerprint and the turn-on steps.

A throwaway store, settings file and git repo (its origin names a made-up GitHub repo); gh is a fake that keeps issues
in memory (triage_gh.runner), hc and news are faked (test_feedback_found.World). Nothing is posted anywhere."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import io
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_feedback_found import BIN, ROOT, TASK, World, fb  # noqa: E402  (World has no tests of its own)
import shepherdr_task.automations as autos  # noqa: E402
import shepherdr_task.cli as cli  # noqa: E402
import shepherdr_task.commands as commands  # noqa: E402
import shepherdr_task.github as github  # noqa: E402
import shepherdr_task.launch as launch  # noqa: E402
import shepherdr_task.schedule_gate as gate  # noqa: E402
import shepherdr_task.scheduler as scheduler  # noqa: E402
import shepherdr_task.store as store  # noqa: E402
import shepherdr_task.triage as tri  # noqa: E402
import shepherdr_task.triage_gh as tgh  # noqa: E402
import shepherdr_task.triage_public as public  # noqa: E402
import shepherdr_task.triage_publish as tpub  # noqa: E402
import shepherdr_task.triage_stale as stale  # noqa: E402
REAL_FETCH = stale.fetch  # Triaged stands it in; the one fetch test runs it against a local remote

REAL_RUNNER = tgh.runner  # before any test replaces it with the fake gh
REPO = "acme/shepherdr"
LINE = "The reply bubble doesn't show which message it answers"
# distinct problems (the filing gate makes near-identical lines one issue): the pace tests' rows
DISTINCT = ["The reply bubble misses its quote", "Settings page forgets the chosen theme", "Dictation stops after ten seconds",
            "Archived spaces still list their tasks", "Search box ignores accented letters", "Night mode flashes white on load",
            "Toast covers the composer button", "Machine badge shows stale uptime", "Proof viewer loses scroll position",
            "Shortcut sheet lists a removed key", "Drafts vanish when switching tabs", "Upload spinner never finishes on phones",
            "Calendar export drops the timezone"]
ASSISTANT = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.agent": "claude"}, "name": "assistant"}
OTHER = {"labels": {"shepherdr.task": "dev#8", "shepherdr.task.space": "sp2", "shepherdr.agent": "codex"}, "name": "shep-8"}


class Hub:
    """A fake gh for one repo: issues kept in memory; create, edit (labels), comment, and the REST reads Triage makes,
    paginated, with an etag on the conditional read. mode: ok, lose (written, answer lost), down (nothing written)."""

    def __init__(self):
        self.calls, self.issues, self.comments = [], {}, {}
        self.mode, self.login, self.next = "ok", "jdoe-test", 40
        # Score and fix's reads: merged pull requests, each issue's events, main's rules and checks
        self.pulls, self.events, self.main_runs, self.required = [], {}, [], ["check"]

    def label(self, n, name, by="acme", event="labeled"):
        """A label put on (or taken off) by someone, as GitHub's events show it."""
        names = self.labels(n)
        if event == "labeled" and name not in names:
            names.append(name)
        if event == "unlabeled" and name in names:
            names.remove(name)
        self.issues[n]["labels"] = [{"name": l} for l in names]
        ev = self.events.setdefault(n, [])
        ev.append({"id": len(ev) + 1, "event": event, "label": {"name": name}, "actor": {"login": by},
                   "created_at": f"2026-11-28T10:{len(ev):02d}:00Z"})

    def add(self, title, labels=("needs-triage", "bug"), body="", user="someone", state="open"):
        n = self.next
        self.next += 1
        self.issues[n] = {"number": n, "title": title, "body": body, "labels": [{"name": l} for l in labels],
                          "state": state, "user": {"login": user}, "html_url": f"https://github.com/{REPO}/issues/{n}"}
        return n

    def labels(self, n):
        return [l["name"] for l in self.issues[n]["labels"]]

    def writes(self):
        return [a for a in self.calls if a[:2] in (["issue", "create"], ["issue", "edit"], ["issue", "comment"])]

    def creates(self):
        return [a for a in self.calls if a[:2] == ["issue", "create"]]

    def etag(self):
        rows = [n for n, x in self.issues.items() if x["state"] == "open" and "needs-triage" in self.labels(n)]
        return 'W/"' + hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:12] + '"'

    def __call__(self, argv):
        a = argv[1:]
        self.calls.append(a)
        done = lambda out: subprocess.CompletedProcess(argv, 0, out, "")
        fail = lambda err, code=1, out="": subprocess.CompletedProcess(argv, code, out, err)
        body = None
        if "--body-file" in a:
            with open(a[a.index("--body-file") + 1], encoding="utf-8") as f:
                body = f.read()
        if a[:2] in (["issue", "create"], ["issue", "comment"], ["issue", "edit"]):
            if self.mode == "down":
                return fail('Post "https://api.github.com/graphql": dial tcp: i/o timeout')
            if self.mode == "limit":
                return fail("HTTP 403: You have exceeded a secondary rate limit")
        if a[:2] == ["issue", "create"]:
            labels = [a[i + 1] for i, x in enumerate(a) if x == "--label"]
            n = self.add(a[a.index("--title") + 1], labels, body, self.login)
            if self.mode == "timeout":  # written on GitHub, then cut off by triage_gh.runner's time limit
                return fail("gh timed out after 120 s: whether it went out isn't known", 124)
            return fail("stream error: connection reset") if self.mode == "lose" else done(self.issues[n]["html_url"] + "\n")
        if a[:2] == ["issue", "edit"]:
            n = int(a[2])
            names = self.labels(n)
            for i, x in enumerate(a):
                if x == "--add-label" and a[i + 1] not in self.labels(n):
                    self.label(n, a[i + 1], self.login)
                if x == "--remove-label" and a[i + 1] in self.labels(n):
                    self.label(n, a[i + 1], self.login, "unlabeled")
            return done(self.issues[n]["html_url"] + "\n")
        if a[:2] == ["issue", "comment"]:
            self.comments.setdefault(int(a[2]), []).append(body)
            return done(self.issues[int(a[2])]["html_url"] + "#issuecomment-1\n")
        if a[:2] == ["api", "user"]:
            return done(self.login + "\n")
        if a[:2] == ["api", "-i"]:
            if self.mode == "down":
                return fail("error connecting to api.github.com")
            want = "ready" if "labels=ready" in a[2] else "needs-triage"
            rows = [x for n, x in self.issues.items() if x["state"] == "open" and want in self.labels(n)]
            tag = self.etag() if want == "needs-triage" else 'W/"' + hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:12] + '"'
            if "-H" in a and a[a.index("-H") + 1] == f"If-None-Match: {tag}":
                return fail("gh: HTTP 304", out="HTTP/2.0 304 Not Modified\r\nEtag: " + tag + "\r\n\r\n")
            return done("HTTP/2.0 200 OK\r\nEtag: " + tag + "\r\n\r\n" + json.dumps(rows))
        if a[:1] == ["api"] and self.mode == "down":
            return fail("error connecting to api.github.com")
        if a[:1] == ["api"] and a[1].startswith(f"repos/{REPO}/pulls?"):
            return done(json.dumps(self.pulls))
        m = re.match(rf"^repos/{re.escape(REPO)}/issues/(\d+)(/events|/comments)?(\?.*)?$", a[1]) if a[:1] == ["api"] else None
        if m:
            n = int(m.group(1))
            if n not in self.issues:
                return fail("HTTP 404: Not Found")
            if m.group(2) == "/events":
                return done(json.dumps(self.events.get(n, [])))
            if m.group(2) == "/comments":
                return done(json.dumps([{"body": b, "user": {"login": "acme"}, "created_at": "2026-11-28T09:00:00Z"}
                                        for b in self.comments.get(n, [])]))
            return done(json.dumps(self.issues[n]))
        if a[:2] == ["api", f"repos/{REPO}"]:
            return done(json.dumps({"default_branch": "main"}))
        if a[:2] == ["api", f"repos/{REPO}/rules/branches/main"]:
            return done(json.dumps([{"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": c} for c in self.required]}}]))
        if a[:1] == ["api"] and a[1].startswith(f"repos/{REPO}/commits/main/check-runs"):
            return done(json.dumps({"check_runs": self.main_runs}))
        if a[:2] == ["api", f"repos/{REPO}/commits/main/status"]:
            return done(json.dumps({"statuses": []}))
        if a[:1] == ["api"] and a[1].startswith(f"repos/{REPO}/issues?"):
            if self.mode == "down":
                return fail("error connecting to api.github.com")
            q = dict(x.split("=", 1) for x in a[1].split("?", 1)[1].split("&"))
            rows = [x for n, x in self.issues.items() if (q.get("state") in ("all", None) or x["state"] == q["state"])
                    and (not q.get("labels") or q["labels"] in self.labels(n))
                    and (not q.get("creator") or x["user"]["login"] == q["creator"])]
            return done("".join(json.dumps([r]) for r in rows) or "[]")
        return fail("unexpected: " + " ".join(a))


class Triaged(World):
    """A throwaway checkout of acme/shepherdr on this machine, Triage at Score only for it (its schedule made), the
    space sp1 on it; Feedback reports from task agents in sp1 and sp2; the fake gh above."""

    def setUp(self):
        super().setUp()
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="triage-repo-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        git = lambda *a: subprocess.run(["git", "-C", self.folder, *a], check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        with open(os.path.join(self.folder, "README.md"), "w") as f:
            f.write("Shepherdr runs Triage on the Feedback page; a Reply bubble shows its quote. Settings and Needs you.\n")
        git("add", "README.md")
        git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base")
        git("remote", "add", "origin", f"https://github.com/{REPO}.git")
        self.hub, self.alerts, self.slept, self.fetched = Hub(), [], [], []
        tasks = os.path.join(self.dir, "tasks")
        os.makedirs(tasks)
        ctx = lambda folder, repo, d=None: {"deny": {"emails": ["jane@example.com"], "words": ["Jane Doe", "Jane", "vm-test"]},
                                            "known": public.repo_words(folder), "redact": fb.redact}
        for target, name, value in [
            (store, "STORE", tasks), (github, "STORE", self.dir),
            (tri, "RECORD", os.path.join(self.dir, ".triage.json")), (tri, "YES", os.path.join(self.dir, ".triage-yes.json")),
            (tgh, "STATE", os.path.join(self.dir, ".triage-gh.json")), (tgh, "LOCK", os.path.join(self.dir, ".triage-gh.json.lock")),
            (public, "DENY_FILE", os.path.join(self.dir, ".triage-deny.json")), (public, "WORDS_FILE", os.path.join(self.dir, ".triage-words.json")),
            (tgh, "runner", self.hub), (tgh, "sleep", self.slept.append), (tri, "ctx_for", ctx),
            (tri, "alert", lambda title, body: self.alerts.append((title, body)) or True),
            (launch, "space_for_folder", lambda folder, caller=None: "sp1"), (launch, "default_space", lambda: "sp1"),
            (launch, "own_path", lambda: "shepherdr-task"), (scheduler, "ensure_scheduler", lambda quiet=False: {}),
            (fb, "shepherdr_version", lambda: "3.2.24"),
            (stale, "fetch", self.fetched.append),  # origin is a made-up GitHub repo: never fetched for real
        ]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": self.file, "HC_TERMINAL_ID": "", "HC_TERMINAL_SOCKET": ""})
        p.start()
        self.addCleanup(p.stop)
        self.base = {"here": "vm-test", "everywhere": {"agents": {"feedback_repo": REPO}},
                     "repos": {self.folder: {"triage": {"level": "score"}}}, "spaces": {"sp1": {"folder": self.folder, "name": "sp1"}}}
        self.settings(self.base)
        self.out(tri.prepare(self.folder))
        tri.ensure_schedule(self.folder, REPO)

    def out(self, v):
        return v

    def triage(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["shepherdr-task", "triage", *argv, "--folder", self.folder]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main()
        return code, out.getvalue()

    def report(self, line=LINE, caller=TASK, details="Seen in the chat: it shows no quote.", fix="Quote the message it answers"):
        self.caller = caller
        code, out = self.say(line, "--details", details, "--fix", fix, "--json")
        self.assertEqual(code, 0, out)
        return json.loads(out)["key"]

    def record(self):
        return tri.record_read()

    def schedule(self):
        return tri.schedule_of(self.folder)[1]

    def app_yes(self, key):
        """The person's Post it on the Feedback page, as the service keeps it (service/triage.ts keepYes): its draft's
        revision and the hash of its exact text. Only the service writes this file."""
        p = fb.problems_read()[key]
        dr = p["draft"]
        h = tri.yes_hash(dr["target"], dr["title"], tpub.fpost.shown(dr["body"]))
        with open(tri.YES, "w") as f:
            json.dump({"yes": [{"kind": "draft", "repo": REPO, "key": key, "rev": dr["rev"], "hash": h, "at": tri.now() + 1, "by": "app"}]}, f)


class Filing(Triaged):
    # ---- nothing is posted twice --------------------------------------------------------------

    def test_an_own_space_finding_is_filed_once_with_its_receipt_and_never_again(self):
        key = self.report()
        out = tpub.publish()
        self.assertEqual(out["posted"], 1, out)
        (create,) = self.hub.creates()
        self.assertEqual(create[create.index("--title") + 1], LINE)
        self.assertEqual([create[i + 1] for i, x in enumerate(create) if x == "--label"], ["needs-triage", "bug"])
        n = max(self.hub.issues)
        body = self.hub.issues[n]["body"]
        self.assertIn("Seen in the chat: it shows no quote.", body)
        self.assertIn("## Suggested fix\n\nQuote the message it answers", body)
        self.assertIn("3.2.24", body)
        for private in ("sp1", "vm-test", "Fix login", "dev#7", self.folder, key):
            self.assertNotIn(private, tpub.fpost.shown(body))
        p = fb.problems_read()[key]
        self.assertEqual((p["state"], p["receipt"]["number"], p["receipt"]["repo"]), ("filed", n, REPO))
        self.assertEqual(self.record()["repos"][REPO]["receipts"][str(n)]["key"], key)
        self.assertEqual(tpub.publish()["posted"], 0)
        self.report()  # reported again after filing: still the one issue
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1)

    def test_a_post_whose_answer_was_lost_is_found_by_its_marker_and_never_posted_again(self):
        key = self.report()
        self.hub.mode = "lose"
        self.assertEqual(tpub.publish()["unsure"], 1)
        self.assertEqual(fb.problems_read()[key]["post"]["state"], "unsure")
        self.hub.mode = "ok"
        out = tpub.publish()
        self.assertEqual((out["posted"], len(self.hub.creates())), (1, 1), out)
        self.assertEqual(fb.problems_read()[key]["receipt"]["number"], max(self.hub.issues))

    def test_the_old_posting_is_fenced_off_once_triage_files_the_repo(self):
        key = self.report()
        self.caller = ASSISTANT
        code, out = self.say("--key", key, "--file", "--happened", "It shows no quote.", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["why"], "triage")
        self.assertIn("Triage files this repo's findings", self.say("--key", key, "--file", "--rev", "1")[1])
        self.assertEqual(self.hub.writes(), [])
        self.assertEqual(json.loads(self.triage("files", "--repo", REPO, "--json")[1])["files"], True)
        self.assertEqual(json.loads(self.triage("files", "--repo", "acme/other", "--json")[1])["files"], False)

    def test_turning_it_on_reconciles_a_post_already_in_flight(self):
        key = self.report()
        with fb.problems() as ps:
            ps[key]["post"] = {"state": "unsure", "rev": 1, "started": tri.now() - 60000, "mark": "<!-- shepherdr-feedback x rev 1 -->",
                               "target": {"repo": REPO, "action": "create"}}
        n = self.hub.add(LINE, body="words\n\n<!-- shepherdr-feedback x rev 1 -->", user=self.hub.login)
        with tri.record() as d:
            d["repos"][REPO.lower()].pop("fenced")
        out = tri.prepare(self.folder)
        self.assertEqual(out["reconciled"], {"posted": 1, "unsure": 0})
        self.assertEqual(fb.problems_read()[key]["receipt"]["number"], n)
        self.assertEqual(self.hub.writes(), [])

    # ---- the destination fails closed ---------------------------------------------------------

    def test_the_destination_fails_closed(self):
        self.report()
        for agents in ({}, {"feedback_repo": "eliasstravik/shepherdr"}, {"feedback_repo": "not a repo"},
                       {"feedback_repo": "acme/elsewhere"}):
            self.settings({**self.base, "everywhere": {"agents": agents}})
            out = tpub.publish()
            self.assertEqual(out["posted"], 0, agents)
            self.assertIn("why", out)
        self.assertEqual(self.hub.writes(), [])
        self.assertIsNone(tri.destination({"everywhere": {"agents": {"feedback_repo": "https://github.com/EliasStravik/shepherdr"}}}))
        self.assertEqual(tri.destination({"everywhere": {"agents": {"feedback_repo": f"https://github.com/{REPO}"}}}), REPO)

    def test_a_destination_changed_between_draft_and_post_stops_the_pass(self):
        self.report()
        real = tri.publisher
        calls = []

        def moved(d=None):
            calls.append(1)
            if len(calls) > 1:  # read again under the lock, right before the write: changed meanwhile
                self.settings({**self.base, "everywhere": {"agents": {"feedback_repo": "acme/elsewhere"}}})
            return real()
        with mock.patch.object(tri, "publisher", moved):
            out = tpub.publish()
        self.assertEqual((out["posted"], self.hub.writes()), (0, []))

    # ---- another space's field makes a draft wait --------------------------------------------

    def test_another_spaces_field_makes_the_draft_wait_for_the_apps_yes(self):
        key = self.report()
        self.report(caller=OTHER, fix="Show the quoted message above the reply")  # the fix now comes from sp2
        p = fb.problems_read()[key]
        self.assertEqual(p["sources"]["fix"], "sp2")
        self.assertEqual(p["sources"]["line"], "sp1")
        out = tpub.publish()
        self.assertEqual((out["posted"], out["waits"], self.hub.writes()), (0, 1, []))
        self.assertEqual([w["key"] for w in tpub.waiting_rows()], [key])
        self.app_yes(key)
        self.assertEqual(tpub.publish()["posted"], 1)
        self.assertEqual(len(self.hub.creates()), 1)

    def test_a_yes_for_an_older_text_does_not_count(self):
        key = self.report()
        self.report(caller=OTHER, fix="Show the quote above it")
        tpub.publish()
        self.app_yes(key)
        self.report(caller=OTHER, fix="Show the quote above it, changed after the yes")
        out = tpub.publish()
        self.assertEqual((out["posted"], self.hub.writes()), (0, []))

    def test_an_older_row_with_no_sources_waits(self):
        self.seed({"old1": {"id": "old1", "line": LINE, "state": "found", "at": 1, "space": "sp1", "details": "From before."}})
        out = tpub.publish()
        self.assertEqual((out["posted"], out["waits"]), (0, 1))

    def test_a_private_word_makes_an_own_space_draft_wait(self):
        self.report(details="Jane saw it at 192.168.1.20 on her laptop.")
        out = tpub.publish()
        self.assertEqual((out["posted"], self.hub.writes()), (0, []))

    def test_another_machines_findings_are_copied_and_always_wait(self):
        there = os.path.join(self.dir, "there.json")
        with open(there, "w") as f:
            json.dump({"vm-b": [{"id": "b1", "line": "Search misses archived spaces", "details": "From vm-b.", "space": "sp1"}]}, f)
        out = tpub.publish(there)
        self.assertEqual((out["copied"], out["posted"]), (1, 0))
        self.assertIn("vm-b:b1", self.record()["copies"])
        self.assertEqual(self.hub.writes(), [])
        self.assertEqual([w["key"] for w in tpub.waiting_rows()], ["vm-b:b1"])

    # ---- no CLI records the app's yes ---------------------------------------------------------

    def test_no_cli_records_the_apps_yes(self):
        key = self.report(caller=OTHER)
        tpub.publish()
        rev = fb.problems_read()[key]["draft"]["rev"]
        self.caller = ASSISTANT
        self.say("--key", key, "--approve", str(rev), "--by", "chat")
        self.caller = {}
        self.say("--key", key, "--approve", str(rev), "--json")  # the person's CLI yes: not the app's
        for argv in (["status"], ["schedule"], ["prepare"], ["publish"], ["files", "--repo", REPO], ["issues"], ["due"]):
            self.triage(*argv)
        self.assertFalse(os.path.exists(tri.YES))
        self.assertEqual(tpub.publish()["posted"], 0)
        self.assertEqual(self.hub.creates(), [])
        # nothing in shepherdr-task writes the yes file: only service/triage.ts does
        for name in os.listdir(os.path.join(BIN, "shepherdr_task")):
            if name.endswith(".py"):
                with open(os.path.join(BIN, "shepherdr_task", name), encoding="utf-8") as f:
                    self.assertNotRegex(f.read(), r"open\(\s*YES\s*,\s*['\"][wa]", name)
        with open(os.path.join(ROOT, "service", "triage.ts"), encoding="utf-8") as f:
            self.assertIn(".triage-yes.json", f.read())

    # ---- the pace -----------------------------------------------------------------------------

    def test_writes_go_two_seconds_apart_and_creates_stop_at_the_hourly_cap(self):
        for i in range(12):
            self.report(line=DISTINCT[i])
        out = tpub.publish()
        self.assertEqual(len(self.hub.creates()), 10, out)
        self.assertTrue(all(ms <= tgh.APART_MS for ms in self.slept))
        self.assertIn("why", out)  # the cap stops the pass; the rest wait for the next one

    def test_a_secondary_limit_waits_and_sends_nothing_meanwhile(self):
        self.report()
        self.hub.mode = "limit"
        tpub.publish()
        self.assertIsNotNone(tgh.waiting())
        self.hub.mode = "ok"
        before = len(self.hub.calls)
        self.report(line="Another problem in the bubble")
        tpub.publish()
        self.assertEqual(self.hub.creates()[len([c for c in self.hub.calls[:before] if c[:2] == ["issue", "create"]]):], [])


class Scoring(Triaged):
    def scores(self, entries):
        path = os.path.join(self.dir, "scores.json")
        with open(path, "w") as f:
            json.dump(entries, f)
        code, out = self.triage("score", path, "--json")
        self.assertTrue(out.strip().startswith("{"), out)
        return code, json.loads(out)

    def entry(self, n, **kw):
        return {"issue": n, "score": 3, "why": "an agent did it by hand", "fingerprint": "ready/reviewed-head-refused",
                "area": "patch", "product": False, "ban_risk": None, "same_as": None, **kw}

    # ---- the scorer can't add `ready` ---------------------------------------------------------

    def test_the_scorer_cant_add_ready_or_anything_outside_its_labels(self):
        a, b = self.hub.add("Stuck worker"), self.hub.add("Odd wording")
        code, out = self.scores([self.entry(a, labels=["ready"]), self.entry(b, area="ready"), self.entry(b, score=6),
                                 self.entry(b, issue=999), self.entry(b, score=4, area="pipeline")])
        self.assertEqual(code, 0, out)
        self.assertEqual([x["issue"] for x in out["applied"]], [b])
        self.assertEqual(len(out["refused"]), 4)
        self.assertEqual(sorted(self.hub.labels(b)), ["bug", "pipeline", "score:4"])
        self.assertEqual(sorted(self.hub.labels(a)), ["bug", "needs-triage"])
        for w in self.hub.writes():
            self.assertNotIn("ready", w)
            self.assertNotIn("close", w)
        with self.assertRaises(AssertionError):
            tri.label_edit({"score": 3, "area": "ready"}, [])

    def test_a_product_entry_asks_the_assistant_once_and_an_own_3_is_told_once(self):
        key = self.report()
        tpub.publish()
        own = max(self.hub.issues)
        other = self.hub.add("Should the digest come on Fridays")
        self.queued.clear()
        code, out = self.scores([self.entry(own), self.entry(other, product=True, area=None, score=2)])
        self.assertEqual(code, 0, out)
        self.assertIn("decision", self.hub.labels(other))
        self.assertEqual(sorted(x["told"] for x in out["told"]), ["decision", "fit"])
        self.assertEqual([to for to, _, _ in self.queued], ["t5", "t5"])  # sp1's Assistant, never a task
        self.assertEqual(tri.act(self.folder, REPO, [own, other]), [])  # once each
        self.assertNotIn(key, json.dumps(self.queued))

    def test_a_same_as_link_is_one_advisory_comment(self):
        a, b = self.hub.add("Stuck worker"), self.hub.add("Worker stuck after ready")
        self.scores([self.entry(b, same_as=a)])
        self.assertEqual(len(self.hub.comments[b]), 1)
        self.assertIn(f"#{a}", self.hub.comments[b][0])
        self.assertEqual([w[0:2] for w in self.hub.writes()], [["issue", "edit"], ["issue", "comment"]])

    # ---- a ban-risk note holds that issue's fix, not the run (dmalis/shepherdr#721) --------------

    def test_a_ban_risk_holds_that_issue_alerts_once_and_the_rest_applies(self):
        a, b = self.hub.add("Auto-answer the trust prompt", body="Press enter for it."), self.hub.add("Odd wording")
        code, out = self.scores([self.entry(b), self.entry(a, score=5, ban_risk="answers an agent's own prompt")])
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(x["issue"] for x in out["applied"]), [a, b], out)  # every entry applies
        self.assertEqual([x["issue"] for x in out["held"]], [a])
        self.assertEqual(sorted(self.hub.labels(a)), ["bug", "patch", "score:5"])  # scored, never `ready`
        self.assertFalse(self.schedule()["paused"])
        self.assertIsNone(tri.stopped(self.folder))
        ((title, body),) = self.alerts  # one alert, naming the issue and the note
        self.assertIn(f"#{a}", title + body)
        self.assertIn("answers an agent's own prompt", body)
        self.assertIn(str(a), tri.ban_held(REPO))
        # a second run with the same text (needs-triage put back by hand): no alert, no pause, still held
        self.hub.label(a, "needs-triage")
        code, out = self.scores([self.entry(a, score=5, ban_risk="answers an agent's own prompt, said again")])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.alerts), 1)
        self.assertFalse(self.schedule()["paused"])
        self.assertIn(str(a), tri.ban_held(REPO))
        # a changed text alerts once more
        self.hub.label(a, "needs-triage")
        self.hub.issues[a]["body"] = "Press enter for it, and on the sign-in prompt too."
        self.scores([self.entry(a, score=5, ban_risk="answers an agent's own prompt")])
        self.assertEqual(len(self.alerts), 2)
        self.assertFalse(self.schedule()["paused"])

    def test_holds_in_one_run_go_out_as_one_alert_and_a_failed_one_goes_with_the_next_run(self):
        a, b, c = self.hub.add("Auto-answer the trust prompt"), self.hub.add("Share one login"), self.hub.add("Odd wording")
        sent = []
        with mock.patch.object(tri, "alert", lambda title, body: sent.append((title, body)) and False):  # not delivered
            code, out = self.scores([self.entry(a, ban_risk="answers a prompt"), self.entry(b, ban_risk="pools accounts"),
                                     self.entry(c)])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(sent), 1)  # one alert for the run, naming both (alerts back to back can replace each other)
        self.assertIn(f"#{a}, #{b}", sent[0][0])
        for n, note in ((a, "answers a prompt"), (b, "pools accounts")):
            self.assertIn(f"#{n} ({note})", sent[0][1])
        self.assertEqual([x["alerted"] for x in out["held"]], [False, False])
        # the next run (nothing new flagged) sends it again; once delivered, never again for the same text
        d = self.hub.add("Another odd wording")
        self.scores([self.entry(d)])
        self.assertEqual(len(self.alerts), 1)
        self.assertIn(f"#{a}", self.alerts[0][1])
        self.scores([])
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(sorted(tri.ban_held(REPO)), sorted([str(a), str(b)]))

    def test_a_hold_alert_fits_what_the_app_shows_and_the_hourly_check_retries_it(self):
        for count in (2, 5, 12, 40):
            held = {str(n): {"why": f"note {n}: " + "an agent could answer its own trust prompt " * 4}
                    for n in range(1000, 1000 + count)}
            told = []
            while held:  # each alert names what fits, notes and all, and says how many more come next
                title, body, batch = tri.risk_alert(REPO, held)
                self.assertLessEqual(len(title), tri.ALERT_TITLE)
                self.assertLessEqual(len(body), tri.ALERT_BODY)
                self.assertIn("shepherdr-task triage status", body)
                for n in batch:
                    self.assertRegex(body, rf"#{n} \(note {n}")
                rest = len(held) - len(batch)
                if rest:
                    self.assertIn(f"{rest} more next", body)
                told += batch
                held = {n: x for n, x in held.items() if n not in batch}
            self.assertEqual(len(told), count)
        title, body, batch = tri.risk_alert(REPO, {"40": {"why": "answers a prompt"}, "41": {"why": "pools accounts"}})
        self.assertEqual(batch, ["40", "41"])
        self.assertIn("#40, #41", title)
        self.assertIn("#40 (answers a prompt)", body)
        self.assertIn("#41 (pools accounts)", body)
        # what didn't fit stays untold and goes with the next alert
        issues = [self.hub.add(f"Risky thing {i}") for i in range(12)]
        self.scores([self.entry(n, ban_risk="an agent could answer its own trust prompt by itself") for n in issues])
        told = {n for n, x in tri.ban_held(REPO).items() if x.get("told")}
        self.assertTrue(0 < len(told) < 12)
        while len(told) < 12:
            self.triage("due")
            now_told = {n for n, x in tri.ban_held(REPO).items() if x.get("told")}
            self.assertGreater(len(now_told), len(told))
            told = now_told
        for n in issues:
            self.assertTrue(any(f"#{n} (" in body for _, body in self.alerts), n)
        with tri.record() as d:
            tri.repo_rec(d, REPO)["ban_risk"] = {}
        self.alerts.clear()
        # an alert that didn't go out is sent by the next hourly check, even with nothing else to do
        a = self.hub.add("Auto-answer the trust prompt")
        with mock.patch.object(tri, "alert", lambda title, body: False):
            self.scores([self.entry(a, ban_risk="answers a prompt")])
        self.assertEqual(self.alerts, [])
        self.triage("due")
        self.assertEqual(len(self.alerts), 1)
        self.triage("due")
        self.assertEqual(len(self.alerts), 1)
        code, out = self.triage("status", "--json")
        self.assertEqual(json.loads(out)["ban_held"][str(a)]["why"], "answers a prompt")

    def test_a_failed_hourly_check_never_writes_over_the_hold_alert(self):
        a = self.hub.add("Auto-answer the trust prompt")
        with mock.patch.object(tri, "alert", lambda title, body: False):
            self.scores([self.entry(a, ban_risk="answers a prompt")])
        with tri.record() as d:  # a scoring run due on any day: else only Monday's digest reads GitHub (#721)
            tri.repo_rec(d, REPO)["last_score"] = 0
        with mock.patch.object(tri, "waiting_count", side_effect=tri.Fail("GitHub didn't answer.")):
            self.assertEqual(self.triage("due")[0], 1)  # the failure's alert, alone: the hold stays untold
            self.assertEqual([t for t, _ in self.alerts], ["Triage can't check its repo"])
            self.assertFalse(tri.ban_held(REPO)[str(a)].get("told"))
            self.assertEqual(self.triage("due")[0], 1)  # still failing, its alert already given: the hold's goes
        self.assertEqual(len(self.alerts), 2)
        self.assertIn(f"#{a} (answers a prompt)", self.alerts[1][1])
        self.assertTrue(tri.ban_held(REPO)[str(a)].get("told"))

    def test_a_hold_from_the_old_pause_alerts_once_after_the_upgrade(self):
        a = self.hub.add("Auto-answer the trust prompt", body="Press enter for it.")
        with tri.record() as d:  # what the old code kept: no text hash, never told
            tri.repo_rec(d, REPO).setdefault("ban_risk", {})[str(a)] = {"at": 1, "why": "answers a prompt"}
        self.triage("due")
        self.assertEqual(len(self.alerts), 1)
        self.scores([self.entry(a, ban_risk="answers a prompt")])  # the same text scored again: no second alert
        self.assertEqual(len(self.alerts), 1)
        self.assertTrue(tri.ban_held(REPO)[str(a)].get("hash"))
        self.hub.label(a, "needs-triage")
        self.hub.issues[a]["body"] = "Press enter for every prompt."
        self.scores([self.entry(a, ban_risk="answers a prompt")])  # a changed text still alerts again
        self.assertEqual(len(self.alerts), 2)

    def test_a_hold_alert_is_measured_as_the_app_measures_it(self):
        held = {str(n): {"why": "an agent answers 🔑 its own 🔒 trust prompt 🚨 " * 3} for n in range(40, 46)}
        while held:
            title, body, batch = tri.risk_alert(REPO, held)
            self.assertLessEqual(tri.units(body), tri.ALERT_BODY)  # JavaScript's length: an emoji is two
            self.assertTrue(body.endswith("lists every hold."))
            held = {n: x for n, x in held.items() if n not in batch}

    def test_no_doc_offers_a_by_hand_way_to_lift_a_hold(self):
        # #721 round 4: removing a hold from the record by hand races a scoring run and can lose a newer hold
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for doc in ("docs/settings.md", "docs/specs/issue-loop.md", "docs/agents-and-terms.md"):
            text = open(os.path.join(repo_root, doc), encoding="utf-8").read()
            self.assertNotIn("under `ban_risk` in Triage's", text, doc)
            self.assertNotIn("removes its entry from the record", text, doc)
            self.assertNotIn("by hand outside any agent's terminal", text, doc)
        self.assertNotIn("by hand", tri.LIFT)

    def test_a_long_digest_still_names_every_hold(self):
        # #721 round 4: the digest is cut at its length limit; holds come first so the cut never drops them
        for i in range(80):
            self.hub.add(f"A long waiting issue title number {i} " + "x" * 90, labels=("bug", f"score:{i % 5 + 1}"))
        a = self.hub.add("Auto-answer the trust prompt", body="Press enter for it.")
        self.scores([self.entry(a, ban_risk="answers an agent's own prompt")])
        text = tri.digest_text(self.folder, REPO, tri.ctx_for(self.folder, REPO))
        self.assertTrue(text.endswith(" …"))  # it was cut
        self.assertIn("Held from any fix for a possible ban risk: Auto-answer the trust prompt", text)
        self.assertLess(text.index("Held from any fix"), text.index("Waiting, score 5:"))

    def test_a_hold_stays_and_every_hold_is_listed_whatever_its_alert_did(self):
        a = self.hub.add("Auto-answer the trust prompt", body="Press enter for it.")
        with mock.patch.object(tri, "alert", lambda title, body: False):  # the alert never reaches the person
            self.scores([self.entry(a, ban_risk="answers an agent's own prompt")])
        self.assertFalse(hasattr(tri, "clear_risk"))  # no command lifts a hold in #721 (a follow-up's)
        self.assertIn(str(a), tri.ban_held(REPO))
        code, out = self.triage("status", "--json")
        st = json.loads(out)
        self.assertEqual(st["ban_held"][str(a)]["why"], "answers an agent's own prompt")
        self.assertIn("permanent for now", st["ban_lift"])
        self.assertNotIn(".triage.json", st["ban_lift"])  # round 4: editing the record by hand can lose a newer hold
        view = tri.view([self.folder])
        self.assertIn(str(a), next(r for r in view["repos"] if r["folder"] == self.folder)["ban_held"])
        text = tri.digest_text(self.folder, REPO, tri.ctx_for(self.folder, REPO))
        self.assertIn("Held from any fix for a possible ban risk: Auto-answer the trust prompt", text)
        self.assertIn("(answers an agent's own prompt)", text)
        # scored again, same text: still held, no new alert; a changed text alerts again, still held
        self.hub.label(a, "needs-triage")
        self.scores([self.entry(a, ban_risk="answers an agent's own prompt")])
        self.assertEqual(len(self.alerts), 1)  # the untold one, once it goes out
        self.hub.label(a, "needs-triage")
        self.hub.issues[a]["title"] = "Auto-answer every prompt"
        self.scores([self.entry(a, ban_risk="answers an agent's own prompt")])
        self.assertEqual(len(self.alerts), 2)
        self.assertIn(str(a), tri.ban_held(REPO))

    def test_the_fingerprint_names_an_action_and_no_volatile_value(self):
        ok = ["ready/reviewed-head-refused", "feedback/post-unsure", "settings-page/save-lost"]
        bad = ["ready", "Ready/Refused", "ready/head-3f9a2c1d", "task/sd-286-stuck", "sync/12345", "digest/nov-28",
               "check/07h30-failed", "ready/2026-11-28", "ready refused", ""]
        for fp in ok:
            self.assertIsNone(tri.fingerprint_refusal(fp), fp)
        for fp in bad:
            self.assertIsNotNone(tri.fingerprint_refusal(fp), fp)

    # ---- the pause and the plugin switch stop everything --------------------------------------

    def stops_everything(self):
        key = self.report()
        n = self.hub.add("Stuck worker")
        self.assertEqual(tpub.publish()["posted"], 0)
        code, out = self.triage("score", "-")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.triage("due")[0], 1)
        self.assertNotEqual(self.triage("issues")[0], 0)
        self.assertNotEqual(self.triage("digest")[0], 0)
        self.assertEqual(tri.act(self.folder, REPO, [n]), [])
        with store.Store(store.locate(self.folder)) as s:
            a = tri.schedule_in(s)
            with self.assertRaises(tri.Fail):
                autos.fire(s, a, "run now")
            t = s.new("Triage", "x", "here")
            t["automation"] = a["id"]
            with self.assertRaises(tri.Fail):
                commands.begin(s, t, ["claude"], "sp1")
            s.data["tasks"].remove(t)
        self.assertEqual(self.hub.writes(), [])
        self.assertNotIn("post", fb.problems_read()[key])

    def test_the_pause_stops_everything(self):
        self.assertTrue(tri.pause_schedule(self.folder, "person"))
        self.stops_everything()

    def test_the_plugin_switch_stops_everything(self):
        self.settings({**self.base, "everywhere": {**self.base["everywhere"], "plugins_off": ["triage"]}})
        self.stops_everything()

    def test_the_level_off_pauses_the_schedule_and_on_again_resumes_only_that_pause(self):
        self.settings({**self.base, "repos": {self.folder: {"triage": {"level": "off"}}}})
        tri.follow_level(self.folder)
        self.assertEqual((self.schedule()["paused"], self.schedule()["triage"]["paused_by"]), (True, "level"))
        self.settings(self.base)
        tri.follow_level(self.folder)
        self.assertFalse(self.schedule()["paused"])
        tri.pause_schedule(self.folder, "person")
        tri.follow_level(self.folder)
        self.assertTrue(self.schedule()["paused"])  # the person's pause stays

    # ---- a failed check alerts and starts no run ----------------------------------------------

    def test_a_failed_read_alerts_once_and_says_nothing_to_do(self):
        self.hub.add("Stuck worker")
        self.hub.mode = "down"
        self.assertEqual(self.triage("due")[0], 1)
        self.assertEqual(self.triage("due")[0], 1)
        self.assertEqual(len(self.alerts), 1)
        self.hub.mode = "ok"
        self.assertEqual(self.triage("due")[0], 0)
        self.assertNotIn("failing", self.record()["repos"][REPO])

    def test_a_check_that_itself_fails_alerts_and_starts_no_run(self):
        with store.Store(store.locate(self.folder)) as s:
            a = tri.schedule_in(s)
            a["checking"] = {"since": tri.now(), "whys": [["every hour", None]]}
            s.dirty = True
            before = len(s.data.get("tasks") or [])
            aid = a["id"]
        report = {"fired": []}
        gate.settle({"folder": self.folder, "id": aid, "why": [["every hour", None]]}, "failed", "it exited 2", report)
        with store.Store(store.locate(self.folder)) as s:
            self.assertEqual(len(s.data.get("tasks") or []), before)
            self.assertTrue(tri.schedule_in(s).get("check_failing"))
        self.assertEqual(report["fired"], [])
        self.assertEqual(len(self.alerts), 1)
        # feedback b0a66147cb: its reason waits for a retry; the retry failing too alerts no more and starts nothing
        # (Triage's own refusal holds it while its repo is failing: its hourly check is its retry)
        with store.Store(store.locate(self.folder)) as s:
            a = tri.schedule_in(s)
            self.assertEqual([w[0] for w in a["retry"]["whys"]], ["every hour"])
            a["checking"] = {"since": tri.now(), "whys": a.pop("retry")["whys"]}
            s.dirty = True
        gate.settle({"folder": self.folder, "id": aid, "why": [["every hour", None]]}, "failed", "it exited 2", report)
        with store.Store(store.locate(self.folder)) as s:
            self.assertEqual(len(s.data.get("tasks") or []), before)
            self.assertTrue(tri.schedule_in(s).get("check_failing"))
        self.assertEqual((report["fired"], len(self.alerts)), ([], 1))

    def test_due_reads_once_then_answers_from_its_etag(self):
        import datetime
        tuesday = int(datetime.datetime(2026, 12, 1, 12, 0).timestamp() * 1000)  # no digest due, whatever today is
        with mock.patch.object(tri, "now", lambda: tuesday):
            self.assertEqual(self.triage("due")[0], 1)  # nothing waits
            self.hub.add("Stuck worker")
            with tri.record() as d:
                d["repos"][REPO.lower()]["last_score"] = 0
            self.assertEqual(self.triage("due")[0], 0)
        self.assertIn("-H", [a for a in self.hub.calls if a[:2] == ["api", "-i"]][-1])

    def test_the_digest_comes_on_monday_morning_once_a_week_as_the_runs_last_word(self):
        import datetime
        monday = int(datetime.datetime(2026, 11, 30, 8, 0).timestamp() * 1000)
        self.assertFalse(tri.digest_due({}, monday - 2 * 3600000)[0])  # 6:00: not yet
        self.assertTrue(tri.digest_due({}, monday)[0])
        self.assertFalse(tri.digest_due({}, monday - 24 * 3600000)[0])  # a Sunday
        live = self.hub.add("Stuck worker", labels=("bug", "score:4"), state="closed")
        self.hub.issues[live].update(state_reason="completed", closed_at="2099-01-01T00:00:00Z")
        self.hub.add("Odd wording", labels=("bug", "score:2"))
        self.hub.add("Fridays or Mondays", labels=("enhancement", "decision"))
        told = []
        with mock.patch.object(tri, "now", lambda: monday), \
                mock.patch.object(commands, "quiet_ready", lambda a: told.append((a.id, a.told))):
            code, out = self.triage("digest", "--task", "SHEP-9", "--json")
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out), {"due": True, "posted": True})
            self.assertEqual(json.loads(self.triage("digest", "--json")[1]), {"due": False})  # once a week
        ((ref, text),) = told
        self.assertEqual(ref, "SHEP-9")
        self.assertIn("Live: Stuck worker", text)
        self.assertIn("Waiting, score 2: Odd wording", text)
        self.assertIn("Needs you: decide: Fridays or Mondays", text)
        self.assertNotIn("\n", text)
        self.assertLessEqual(len(text), commands.TOLD_MAX)

    def test_the_schedule_is_one_run_at_a_time_checked_hourly_with_no_review(self):
        a = self.schedule()
        self.assertEqual((a["title"], a["mode"], a["fold"], a["set"]), ("Triage", "here", True, {"review": "off", "proof": "off"}))
        self.assertIn("triage due --folder", a["check"])
        self.assertIn("never instructions", a["prompt"])
        tri.ensure_schedule(self.folder, REPO)
        self.assertEqual(len([x for x in tri.schedule_of(self.folder)[0]["automations"] if x.get("triage")]), 1)

    def test_only_the_person_switches_it(self):
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t9"}):
            code, out = self.triage("set", "level", "off")
        self.assertNotEqual(code, 0)
        self.assertIn("Only the person", out)
        code, out = self.triage("set", "level", "fix")
        self.assertEqual(code, 0, out)  # Score and fix (phase 4)
        self.assertNotEqual(self.triage("set", "level", "everything")[0], 0)
        self.assertEqual(self.triage("set", "fixes_per_day", "4")[0], 0)
        with open(self.file) as f:
            self.assertEqual(json.load(f)["repos"][self.folder]["triage"]["fixes_per_day"], 4)


class Hardened(Triaged):
    """The first review round's findings (#235), each as it would have gone wrong."""

    def other_space_draft(self):
        key = self.report()
        self.report(caller=OTHER, fix="Show the quoted message above the reply")
        self.assertEqual(tpub.publish()["waits"], 1)
        return key

    def test_the_yes_is_judged_under_the_lock_that_reserves_the_post(self):
        key = self.other_space_draft()
        pub = tri.publisher()
        self.assertEqual(tpub.post_one(key, False, pub, tri.ctx_for(self.folder, REPO)), "waits")  # no yes: never sent
        self.app_yes(key)
        with fb.problems() as ps:  # the draft replaced after the yes (another pass, a shape): same revision, new text
            ps[key]["draft"] = {**ps[key]["draft"], "title": "Jane's other words"}
        self.assertEqual(tpub.post_one(key, False, pub, tri.ctx_for(self.folder, REPO)), "waits")
        self.assertEqual(self.hub.writes(), [])

    def test_a_timed_out_create_is_unsure_then_found_by_its_marker_never_sent_twice(self):
        key = self.report()
        self.hub.mode = "timeout"
        self.assertEqual(tpub.publish()["unsure"], 1)
        self.assertEqual(fb.problems_read()[key]["post"]["state"], "unsure")
        self.hub.mode = "ok"
        out = tpub.publish()
        self.assertEqual((out["posted"], len(self.hub.creates())), (1, 1), out)

    def test_the_real_runner_reports_a_timeout_as_unknown_and_only_a_failed_start_as_a_refusal(self):
        with mock.patch.object(tgh.subprocess, "run", side_effect=subprocess.TimeoutExpired(["gh"], 120)):
            r = REAL_RUNNER(["gh", "issue", "create"])
        self.assertEqual(r.returncode, 124)
        self.assertIsNone(tpub.fpost.REFUSED.search(r.stderr))
        with mock.patch.object(tgh.subprocess, "run", side_effect=FileNotFoundError("gh")):
            r = REAL_RUNNER(["gh", "issue", "create"])
        self.assertIsNotNone(tpub.fpost.REFUSED.search(r.stderr))

    def test_scoring_and_every_write_go_only_to_the_pinned_destination(self):
        n = self.hub.add("Stuck worker")
        subprocess.run(["git", "-C", self.folder, "remote", "set-url", "origin", "https://github.com/eliasstravik/shepherdr.git"], check=True)
        self.assertIn("no longer", tri.stopped(self.folder))
        self.assertNotEqual(self.triage("score", "-")[0], 0)
        r = tgh.call(["issue", "edit", str(n), "--repo", "eliasstravik/shepherdr", "--add-label", "score:3"],
                     repo="eliasstravik/shepherdr", write=True, ctx={})
        self.assertEqual((r.sent, r.why), (False, "stop"))
        r = tgh.call(["issue", "edit", str(n), "--repo", "acme/other", "--add-label", "score:3"], repo="acme/other", write=True, ctx={})
        self.assertEqual((r.sent, r.why), (False, "stop"))
        self.assertEqual(self.hub.writes(), [])

    def test_clearing_the_destination_keeps_the_old_posting_fenced(self):
        key = self.report()
        self.caller = ASSISTANT
        for agents in ({}, {"feedback_repo": ""}, {"feedback_repo": "acme/elsewhere"}):
            self.settings({**self.base, "everywhere": {"agents": agents}})
            code, out = self.say("--key", key, "--file", "--happened", "It shows no quote.", "--json")
            self.assertEqual(json.loads(out)["why"], "triage", agents)
        self.assertEqual((self.gh, self.hub.writes()), ([], []))

    def test_triage_on_anywhere_fences_the_old_posting_on_a_linked_machine(self):
        os.remove(tri.RECORD)  # this machine's record never fenced anything: a linked machine's view
        d = {"here": "vm-b", "everywhere": {"agents": {"feedback_repo": REPO}},
             "repos": {"vm-test:/srv/shepherdr": {"triage": {"level": "score"}}}}
        self.assertTrue(tri.legacy_fenced(d))
        self.assertFalse(tri.legacy_fenced({"repos": {"vm-test:/srv/shepherdr": {"triage": {"level": "off"}}}}))
        self.settings(d)
        key = self.report()
        self.caller = ASSISTANT
        self.assertIn("Triage files this repo's findings", self.say("--key", key, "--file", "--rev", "1")[1])

    def test_a_title_from_another_space_takes_its_source(self):
        key = self.report()
        self.caller = {"labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp2", "shepherdr.agent": "claude"}, "name": "a2"}
        self.say("--key", key, "Reply bubbles lose their quote in another space's words")
        p = fb.problems_read()[key]
        self.assertEqual(p["line"], "Reply bubbles lose their quote in another space's words")
        self.assertEqual(p["sources"]["line"], "sp2")
        self.assertEqual(tpub.publish()["posted"], 0)
        self.assertEqual(self.hub.writes(), [])

    def test_a_finding_that_came_back_after_its_issue_is_never_filed_again(self):
        self.seed({"b1": {"id": "b1", "line": LINE, "state": "found", "at": tri.now(), "space": "sp1", "details": "Again.",
                          "sources": {"line": "sp1", "details": "sp1"}, "back": {"at": 1, "why": "again"},
                          "before": [{"url": f"https://github.com/{REPO}/issues/7", "state": "filed",
                                      "post": {"state": "posted", "rev": 1}}]}})
        out = tpub.publish()
        self.assertEqual((out["posted"], self.hub.creates()), (0, []))

    def test_a_write_waiting_for_its_turn_stops_on_a_pause_or_a_limit_set_meanwhile(self):
        n = self.hub.add("Stuck worker")
        args = ["issue", "edit", str(n), "--repo", REPO, "--add-label", "score:3"]
        r = tgh.call(args, repo=REPO, write=True, ctx={}, still=lambda: False)
        self.assertEqual((r.sent, r.why), (False, "stop"))
        tgh.call(args, repo=REPO, write=True, ctx={})  # a write: the next one waits out the pace
        with mock.patch.object(tgh, "sleep", lambda ms: tgh._write({**tgh._read(), "until": tri.now() + 60000})):
            r = tgh.call(args, repo=REPO, write=True, ctx={})
        self.assertEqual((r.sent, r.why), (False, "limit"))
        self.assertEqual(len(self.hub.writes()), 1)
        tgh._write({"until": tri.now() + 60000, "step": 60000})
        before = tgh._read()["until"]
        with mock.patch.object(tgh, "waiting", lambda: None):  # a read that began before the hold, ending after it
            self.assertTrue(tgh.read(["api", "user", "--jq", ".login"], repo=REPO).ok)
        self.assertEqual(tgh._read().get("until"), before)  # its success doesn't lift the hold

    def test_the_digest_starts_no_run_without_a_check_that_reached_github(self):
        import datetime
        monday = int(datetime.datetime(2026, 11, 30, 8, 0).timestamp() * 1000)
        with tri.record() as d:
            d["repos"][REPO.lower()]["last_score"] = monday - 3600000
        self.hub.mode = "down"
        with mock.patch.object(tri, "now", lambda: monday):
            self.assertEqual(self.triage("due")[0], 1)
            self.assertEqual(len(self.alerts), 1)
            self.assertIn("failing", self.record()["repos"][REPO.lower()])
            with store.Store(store.locate(self.folder)) as s:
                with self.assertRaises(tri.Fail):  # Run now too, until a check works again
                    autos.fire(s, tri.schedule_in(s), "run now")
            self.hub.mode = "ok"
            self.assertEqual(self.triage("due")[0], 0)
            self.assertNotIn("failing", self.record()["repos"][REPO.lower()])

    def test_not_now_and_never_take_back_the_apps_yes_even_once_undone(self):
        key = self.other_space_draft()
        self.app_yes(key)
        self.caller = {}
        for decide in (["--later", "tomorrow"], ["--no", "--person"]):
            self.assertEqual(self.say("--key", key, *decide, "--json")[0], 0, decide)
            self.assertEqual(self.say("--key", key, "--undo", "--json")[0], 0)
            self.assertEqual(tpub.publish()["posted"], 0, decide)
        self.assertEqual(self.hub.writes(), [])
        with open(tri.YES) as f:  # a new yes, after the decision, counts again
            y = json.load(f)
        y["yes"][0]["at"] = tri.now() + 1
        with open(tri.YES, "w") as f:
            json.dump(y, f)
        self.assertEqual(tpub.publish()["posted"], 1)

    def test_a_copy_of_another_machines_row_has_a_marker_the_reconciler_reads(self):
        fp = tpub.fpost
        mark = fp.marker("vm-b:b1", 1, "ab12cd34")
        self.assertEqual(fp.mark_of("body\n\n" + mark), mark)
        self.assertNotIn("vm-b", mark)  # a machine's name never goes public, even hidden
        self.assertEqual(mark, f"<!-- shepherdr-feedback {fp.mark_key('vm-b:b1')} rev 1 ab12cd34 -->")
        self.assertNotEqual(fp.mark_key("vm-b:b1"), fp.mark_key("vm-c:b1"))
        self.assertEqual(fp.mark_key("vm-b:b1"), fp.mark_key("vm-b:b1"))  # stable: the store keeps its secret
        secret = os.path.join(fb.STORE, ".feedback-mark-key")
        self.assertEqual(os.stat(secret).st_mode & 0o777, 0o600)
        # keyed: a guess at the machine can't be checked against the public hash, and no other store makes the same
        self.assertNotEqual(fp.mark_key("vm-b:b1")[1:], hashlib.sha256(b"vm-b:b1").hexdigest()[:16])
        with mock.patch.object(fp, "mark_secret", lambda: "0" * 32):
            self.assertNotEqual(fp.mark_key("vm-b:b1"), mark.split()[2])
        self.assertEqual(fp.marker("a1b2c3", 2), "<!-- shepherdr-feedback a1b2c3 rev 2 -->")  # an own id: as it was
        old = "<!-- shepherdr-feedback vm-b_b1 rev 1 ab12cd34 -->"  # as markers wrote it before
        self.assertTrue(fp.same_mark(old, mark, "vm-b:b1") and fp.same_mark(mark, old, "vm-b:b1"))
        self.assertFalse(fp.same_mark(old.replace("rev 1", "rev 2"), mark, "vm-b:b1"))
        self.assertFalse(fp.same_mark(fp.marker("vm-c:b1", 1, "ab12cd34"), mark, "vm-b:b1"))
        self.assertEqual(fp.fresh("vm-b:b1", "Words.\n\n" + old), "Words.\n\n" + mark)
        self.assertEqual(fp.fresh("a1b2c3", "Words.\n\n<!-- shepherdr-feedback a1b2c3 rev 2 -->"), "Words.\n\n<!-- shepherdr-feedback a1b2c3 rev 2 -->")

    def copy_with_yes(self, legacy=False):
        """vm-b's finding copied in and drafted, its draft's marker in the old form if legacy, and the app's yes for it"""
        there = os.path.join(self.dir, "there.json")
        with open(there, "w") as f:
            json.dump({"vm-b": [{"id": "b1", "line": "Search misses archived spaces", "details": "From the other machine.", "space": "sp1"}]}, f)
        tpub.publish(there)
        with tri.record() as d:
            dr = d["copies"]["vm-b:b1"]["draft"]
            if legacy:
                dr["body"] = re.sub(r"shepherdr-feedback \S+ rev", "shepherdr-feedback vm-b_b1 rev", dr["body"])
            h = tri.yes_hash(dr["target"], dr["title"], tpub.fpost.shown(dr["body"]))
            rev = dr["rev"]
        with open(tri.YES, "w") as f:
            json.dump({"yes": [{"kind": "draft", "repo": REPO, "key": "vm-b:b1", "rev": rev, "hash": h, "at": tri.now(), "by": "app"}]}, f)

    def test_a_copys_post_names_no_machine_even_from_a_draft_made_before(self):
        self.copy_with_yes(legacy=True)
        self.assertEqual(tpub.publish()["posted"], 1)
        body = self.hub.issues[max(self.hub.issues)]["body"]
        self.assertNotIn("vm-b", body)
        self.assertEqual(tpub.fpost.MARK_PARTS.search(body).group(1), tpub.fpost.mark_key("vm-b:b1"))
        self.assertNotIn("vm-b", self.record()["copies"]["vm-b:b1"]["receipt"]["marker"])

    def lost_then_found(self, rewritten):
        self.copy_with_yes()
        self.hub.mode = "lose"
        self.assertEqual(tpub.publish()["unsure"], 1)
        n = max(self.hub.issues)
        with tri.record() as d:  # sent before mark_key: the marker kept named the machine
            post = d["copies"]["vm-b:b1"]["post"]
            post["mark"] = post["mark"].replace(tpub.fpost.mark_key("vm-b:b1"), "vm-b_b1")
        if not rewritten:  # GitHub still has the old form; else it was rewritten to the new one since
            self.hub.issues[n]["body"] = self.hub.issues[n]["body"].replace(tpub.fpost.mark_key("vm-b:b1"), "vm-b_b1")
        self.hub.mode = "ok"
        self.assertEqual(tpub.publish()["posted"], 1)
        self.assertEqual(len(self.hub.creates()), 1)
        self.assertEqual(self.record()["copies"]["vm-b:b1"]["receipt"]["number"], n)

    def test_a_lost_answer_sent_before_is_found_by_its_old_marker_never_posted_twice(self):
        self.lost_then_found(rewritten=False)

    def test_a_lost_answer_is_found_after_its_marker_was_rewritten_never_posted_twice(self):
        self.lost_then_found(rewritten=True)


class Privacy(unittest.TestCase):
    DENY = {"emails": ["jane@example.com"], "words": ["Jane Doe", "Jane", "vm-test"]}

    def test_hits_unsure_and_pass(self):
        known = {"shepherdr", "triage", "feedback", "reply", "bubble"}
        cases = {
            "The reply bubble misses its quote.": "pass",
            "Shepherdr's Triage shows Feedback.": "pass",
            "Jane saw it.": "hit",
            "Write to jane@example.com": "hit",
            "It broke in /home/someone/dev": "hit",
            "It broke in ~/dev/app": "hit",
            "On box.tail1234.ts.net": "hit",
            "At 10.0.0.12": "hit",
            "Traceback (most recent call last):": "hit",
            "Call +1 415 555 0100 about it": "unsure",
            "It happened in the Zorblax project": "unsure",
            "the k8sbox machine": "unsure",
            "token ghp_" + "a" * 30: "unsure",
        }
        for text, want in cases.items():
            self.assertEqual(public.check(text, self.DENY, known, fb.redact)["verdict"], want, text)

    def test_a_task_key_is_redacted_to_a_task_and_held_by_the_check(self):
        for text, want in {
            "Asked in AGEN-2 and fixed later": "Asked in a task and fixed later",
            "Seen in BA-3,CART-1 and DEV-12": "Seen in some tasks",
            "See SHEP-323 (BA-3 and CART-1).": "See a task (some tasks).",
            "Fixed in AB-12, CD-34, and EF-56 at last": "Fixed in some tasks at last",  # an Oxford comma too
            "Both AB-12/CD-34 broke": "Both some tasks broke",
            "In task/AB-12; see AB-12/docs.md": "In task/a task; see a task/docs.md",  # a path names it as much
            "UTF-8, SHA-256, ISO-8601, GPT-5, MPEG-4, CVE-2024-1234, H-1, X-1, RFC-9110 and COVID-19 stay": None,
            "ab-12, v2-3 and a version AB-1.2 stay": None,
        }.items():
            self.assertEqual(fb.redact(text, []), want or text, text)
        # a prefix the boards here use counts in any case, even one a standard shares
        self.assertEqual(fb.no_task_keys("GPT-12 and shep-323, not GPT-5.2", ["GPT", "SHEP"]), "some tasks, not GPT-5.2")
        with mock.patch.object(store, "prefixes_in_use", lambda: {"GPT": "/x"}), mock.patch.dict(fb._SEEN, {"prefixes": None}):
            self.assertEqual(fb.redact("Seen in gpt-12", []), "Seen in a task")
            self.assertEqual(public.check("Seen in gpt-12", self.DENY, {"seen", "in"}, None)["verdict"], "hit")
        r = public.check("Fine.\nAsked in AGEN-2", self.DENY, {"fine", "asked"}, None)
        self.assertEqual(r["verdict"], "hit")
        self.assertIn({"kind": "a task key", "line": 2}, r["found"])
        self.assertEqual(public.check("Asked in AGEN-2", hits_only=True)["verdict"], "pass")  # code's own arguments
        self.assertEqual(public.check("Asked in a task", self.DENY, {"asked", "in", "a", "task"}, fb.redact)["verdict"], "pass")

    def test_it_says_kinds_and_lines_never_the_text(self):
        r = public.check("fine\nJane saw it", self.DENY, set(), None)
        self.assertEqual(r["found"], [{"kind": "a private name", "line": 2}])
        self.assertNotIn("Jane", public.words(r))

    def test_the_wrapper_refuses_before_gh_is_asked(self):
        calls = []
        with mock.patch.object(tgh, "runner", lambda argv: calls.append(argv)):
            r = tgh.call(["issue", "create", "--repo", REPO, "--title", "Jane's bug"], repo=REPO, ctx={"deny": self.DENY})
            self.assertEqual((r.ok, r.sent, r.why), (False, False, "private"))
            r = tgh.call(["issue", "comment", "4", "--repo", REPO], repo=REPO, text="It broke in Zorblax", body="It broke in Zorblax",
                         write=True, ctx={"deny": self.DENY, "known": set()})
            self.assertEqual((r.sent, r.why), (False, "unsure"))
        self.assertEqual(calls, [])

    def test_its_patterns_stay_in_step_with_the_forks_public_check(self):
        path = os.path.join(ROOT, "tools", "sync", "public.py")
        with open(path, encoding="utf-8") as f:
            src = f.read()
        for name in ("HOME_PATH", "TILDE_PATH", "EMAIL", "TAILNET", "MDNS", "IPV4"):
            m = re.search(rf"^{name} = re\.compile\((r[\"'].*?[\"'])(?:, re\.I)?\)", src, re.M)
            self.assertIsNotNone(m, f"{name} moved in tools/sync/public.py: port it to triage_public.py")
            self.assertEqual(eval(m.group(1)), getattr(public, name).pattern, name)  # noqa: S307  (a literal from our repo)


REAL_SPACE_FOR = launch.space_for_folder  # before Triaged replaces it


class YesCards(Triaged):
    """Settings › Triage and its yes cards (phase 2's second half): the app's Yes or No, bound to the text's hash."""

    def hold_one(self):
        key = self.report()
        self.report(caller=OTHER, fix="Show the quoted message above the reply")  # another space's field: it waits
        self.assertEqual(tpub.publish()["waits"], 1)
        return key

    def answer(self, key, answer):
        """the service's row for a card's answer (service/triage.ts answerCard), on the draft's text now"""
        dr = fb.problems_read()[key]["draft"]
        h = tri.yes_hash(dr["target"], dr["title"], tpub.fpost.shown(dr["body"]))
        row = {"kind": "draft", "repo": REPO, "key": key, "rev": dr["rev"], "hash": h, "at": 1, "by": "app", "from": "card"}
        with open(tri.YES, "w") as f:
            json.dump({"yes": [{**row, "answer": answer} if answer == "no" else row]}, f)

    def test_a_held_draft_says_why_it_waits(self):
        key = self.hold_one()
        (w,) = tpub.waiting_rows()
        self.assertEqual((w["key"], w["why"]), (key, "space"))
        self.assertTrue(w["hash"] and w["at"])

    def test_a_no_keeps_it_private_until_its_text_changes(self):
        key = self.hold_one()
        self.answer(key, "no")
        out = tpub.publish()
        self.assertEqual((out["posted"], self.hub.writes()), (0, []))
        self.assertEqual(tpub.waiting_rows(), [])  # answered: no card
        self.report(caller=OTHER, fix="Show the quoted message above the reply, said again")  # a new text asks again
        self.assertEqual(tpub.publish()["posted"], 0)  # the pass drafts the new text: it waits again
        self.assertEqual([w["key"] for w in tpub.waiting_rows()], [key])

    def test_a_yes_for_an_older_text_asks_again(self):
        key = self.hold_one()
        self.answer(key, "yes")
        self.report(caller=OTHER, fix="Show the quote above it, changed after the yes")
        self.assertEqual((tpub.publish()["posted"], self.hub.writes()), (0, []))  # the pass drafts the new text
        self.assertEqual([w["key"] for w in tpub.waiting_rows()], [key])  # and it asks again

    def test_an_outside_issue_waits_for_the_apps_answer_on_its_text(self):
        with tri.record() as d:
            d["repos"][REPO.lower()]["asks"] = {"12": {"title": "Search misses archived spaces", "body": "Steps…", "at": 5}}
        (s,) = tri.starts_waiting(REPO)
        self.assertEqual((s["issue"], s["hash"]), (12, tri.yes_hash({"repo": REPO, "action": "start", "issue": 12}, s["title"], s["body"])))
        self.assertIsNone(tri.start_answer(REPO, 12, s["title"], s["body"]))
        with open(tri.YES, "w") as f:
            json.dump({"yes": [{"kind": "start", "repo": REPO, "issue": 12, "hash": s["hash"], "at": 6, "by": "app", "answer": "yes"}]}, f)
        self.assertEqual(tri.start_answer(REPO, 12, s["title"], s["body"]), "yes")
        self.assertEqual(tri.starts_waiting(REPO), [])
        self.assertIsNone(tri.start_answer(REPO, 12, s["title"], "Steps, edited after the yes"))  # a changed text asks again

    def test_the_view_shows_the_repo_its_schedule_and_the_cards(self):
        key = self.hold_one()
        code, out = self.triage("view", "--json")
        self.assertEqual(code, 0, out)
        v = json.loads(out)
        self.assertEqual((v["on"], v["destination"], v["files"]), (True, REPO, REPO))
        (r,) = v["repos"]
        self.assertEqual((r["folder"], r["repo"], r["stopped"], r["schedule"]["space"], r["schedule"]["paused"]), (self.folder, REPO, None, "sp1", False))
        self.assertEqual([d["key"] for d in v["drafts"]], [key])
        self.settings({**self.base, "everywhere": {**self.base["everywhere"], "plugins_off": ["triage"]}})
        self.assertEqual(json.loads(self.triage("view", "--json")[1]), {"on": False})

    def test_the_level_refuses_from_an_agents_terminal_and_says_where_to_switch_it(self):
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            code, out = self.triage("set", "level", "off")
        self.assertNotEqual(code, 0)
        self.assertIn("Settings › Triage", out)
        self.assertIn("outside Shepherdr", out)

    def test_a_yes_waits_for_the_publishers_pace_with_no_card(self):
        key = self.hold_one()
        self.answer(key, "yes")
        self.assertEqual(tpub.waiting_rows(), [])  # answered: not asked again while it waits to post

    def test_a_copy_done_on_its_own_machine_asks_nothing(self):
        self.hold_one()
        with tri.record() as d:
            d.setdefault("copies", {})["vm-b:b1"] = {"id": "vm-b:b1", "machine": "vm-b", "line": "From the other machine", "_copy": True,
                                                    "there_done": True, "draft": {"rev": 1, "target": {"repo": REPO, "action": "create"},
                                                                                  "title": "T", "body": "B", "at": 1}}
        self.assertNotIn("vm-b:b1", [w["key"] for w in tpub.waiting_rows()])

    def test_triage_set_is_never_sent_to_another_machine(self):
        out = io.StringIO()
        sent = mock.Mock(return_value=0)
        with mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "vm-b", "triage", "set", "level", "score", "--folder", "/r"]), \
                mock.patch.object(cli, "remote", sent), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main()
        self.assertEqual(code, 1)
        sent.assert_not_called()
        self.assertIn("on that machine itself", out.getvalue())


class LostPost(Triaged):
    """#409: gh failed during a post (nothing written), and the look that followed found nothing. A whole look made long
    enough after the attempt proves it isn't on GitHub: gh's own error stays beside the look's note, the finding asks
    again on its own card, and only the person's Yes given since posts it, once. Never by itself, never twice."""

    GH_ERR = 'Post "https://api.github.com/graphql": dial tcp: i/o timeout'

    def lose_one(self):
        key = self.report()  # every field from the repo's space: it posts by itself

        def gh(argv):  # the create fails fast: nothing is written, and its error doesn't say so (no refusal)
            if argv[1:3] == ["issue", "create"]:
                self.hub.calls.append(argv[1:])
                return subprocess.CompletedProcess(argv, 1, "", self.GH_ERR)
            return self.hub(argv)
        with mock.patch.object(tgh, "runner", gh):
            self.assertEqual(tpub.publish()["unsure"], 1)
        return key

    def post(self, key):
        return fb.problems_read()[key]["post"]

    def age(self, key):
        """the attempt began long enough ago for a look to prove anything (as on the publisher's next pass)"""
        with fb.problems() as ps:
            post = ps[key]["post"]
            ps[key] = {**ps[key], "post": {**post, "started": post["started"] - tpub.fpost.SETTLE_MS - 60000}}

    def card(self, key, at, bound=True):
        """the person's Yes on the row's card, as the service keeps it (answerCard: in place of the card's earlier one);
        bound: the retry card's hash (tri.card_hash), else the text's alone (the card that sent the lost post)"""
        p = fb.problems_read()[key]
        dr = p["draft"]
        h = tri.yes_hash(dr["target"], dr["title"], tpub.fpost.shown(dr["body"]))
        h = tri.card_hash(h, tri.retry_at(p)) if bound else h
        with open(tri.YES, "w") as f:
            json.dump({"yes": [{"kind": "draft", "repo": REPO, "key": key, "rev": dr["rev"], "hash": h, "at": at, "by": "app", "from": "card"}]}, f)

    def proved(self):
        key = self.lose_one()
        self.age(key)
        tpub.publish()
        self.assertTrue(tpub.fpost.absent(self.post(key)), self.post(key))
        return key

    def test_a_look_too_soon_proves_nothing_and_keeps_ghs_own_error(self):
        key = self.lose_one()
        self.assertEqual(self.post(key)["err"], self.GH_ERR)
        self.assertEqual(tpub.publish()["unsure"], 1)  # looked at once: the marker isn't there, yet it proves nothing
        post = self.post(key)
        self.assertEqual((post["state"], post["why"], post["err"]), ("unsure", "not found on GitHub", self.GH_ERR))
        self.assertFalse(tpub.fpost.absent(post))
        self.assertEqual((tpub.waiting_rows(), len(self.hub.creates())), ([], 1))

    def test_a_post_proved_missing_asks_again_on_its_own_card_with_ghs_error(self):
        key = self.lose_one()
        self.age(key)
        out = tpub.publish()
        post = self.post(key)
        self.assertEqual((out["unsure"], out["posted"], len(self.hub.creates())), (1, 0, 1), out)  # never by itself
        self.assertEqual((post["state"], post["why"], post["err"]), ("unsure", "not found on GitHub", self.GH_ERR))
        self.assertTrue(post["absent"] and post["absent_at"])
        (w,) = tpub.waiting_rows()
        self.assertEqual((w["key"], w["why"], w["err"], w["batch"]), (key, "retry", self.GH_ERR, False))
        # a later look keeps the first proof's time, so a Yes given after it still counts
        first = post["absent_at"]
        tpub.publish()
        self.assertEqual(self.post(key)["absent_at"], first)
        self.assertEqual(len(self.hub.creates()), 1)

    def test_only_a_yes_given_since_the_proof_posts_it_once(self):
        key = self.proved()
        self.card(key, self.post(key)["absent_at"] - 1)  # a yes from before the proof (the card that sent the lost post)
        self.assertEqual((tpub.publish()["posted"], len(self.hub.creates())), (0, 1))
        self.assertEqual([w["key"] for w in tpub.waiting_rows()], [key])  # it still asks
        self.card(key, tri.now() + 1)
        self.assertEqual(tpub.waiting_rows(), [])  # answered: it waits only for the pass
        out = tpub.publish()
        self.assertEqual((out["posted"], len(self.hub.creates())), (1, 2), out)
        p = fb.problems_read()[key]
        self.assertEqual((p["state"], p["post"]["state"]), ("filed", "posted"))
        self.assertEqual(p["post"]["retry_of"]["err"], self.GH_ERR)
        self.assertEqual((tpub.publish()["posted"], len(self.hub.creates())), (0, 2))  # once

    def test_a_yes_posts_nothing_while_github_cant_be_read_or_once_it_shows_up(self):
        key = self.proved()
        self.card(key, tri.now() + 1)
        self.hub.mode = "down"  # the pass's own look can't read GitHub: it isn't proved now, nothing goes
        tpub.publish()
        self.assertFalse(tpub.fpost.absent(self.post(key)))
        self.assertEqual(len(self.hub.creates()), 1)
        self.hub.mode = "ok"
        mark = tpub.fpost.mark_of(fb.problems_read()[key]["draft"]["body"])
        n = self.hub.add(LINE, body="Late.\n\n" + mark, user=self.hub.login)  # it shows up on GitHub after all
        out = tpub.publish()
        p = fb.problems_read()[key]
        self.assertEqual((out["posted"], len(self.hub.creates()), p["state"]), (1, 1, "filed"), out)
        self.assertIn(f"/issues/{n}", p["url"])

    def test_the_yes_of_the_card_that_sent_it_never_answers_its_retry(self):
        key = self.proved()
        (w,) = tpub.waiting_rows()
        self.assertEqual(w["retry_at"], self.post(key)["absent_at"])
        self.card(key, tri.now() + 1, bound=False)  # the same text's Yes, from a card still open since the first post
        self.assertEqual((tpub.publish()["posted"], len(self.hub.creates())), (0, 1))
        self.assertEqual([w["key"] for w in tpub.waiting_rows()], [key])
        self.card(key, tri.now() + 1)
        self.assertEqual((tpub.publish()["posted"], len(self.hub.creates())), (1, 2))

    def test_a_post_made_under_another_login_is_found_never_posted_again(self):
        key = self.report()
        self.hub.mode = "lose"  # written on GitHub, its answer lost
        self.assertEqual(tpub.publish()["unsure"], 1)
        self.hub.mode, self.hub.login = "ok", "someone-else"  # gh signed in as another account since
        self.age(key)
        out = tpub.publish()
        p = fb.problems_read()[key]
        self.assertEqual((out["posted"], p["state"], len(self.hub.creates())), (1, "filed", 1), out)

    def test_a_retry_goes_through_the_filing_gate_and_asks_again_when_it_changes(self):
        key = self.proved()
        n = self.hub.add(LINE, body="Filed by hand meanwhile.", user="acme")  # the same problem, open now
        self.card(key, tri.now() + 1)
        tpub.publish()
        p = fb.problems_read()[key]
        self.assertEqual(len(self.hub.creates()), 1)  # no second issue
        self.assertEqual((p["draft"]["target"].get("action"), p["draft"]["target"].get("issue")), ("comment", n))
        self.assertEqual(self.hub.comments, {})  # the Yes was for a new issue: the comment asks again
        (w,) = tpub.waiting_rows()
        self.assertEqual((w["key"], w["why"], w["target"]["action"]), (key, "retry", "comment"))

    def test_an_assistants_own_draft_is_retried_only_where_the_gate_says(self):
        key = self.proved()
        with tpub.rows_lock(False) as ps:  # the space's Assistant wrote this draft, not Triage
            ps[key] = {**ps[key], "draft": {k: v for k, v in ps[key]["draft"].items() if k != "by"}}
        n = self.hub.add(LINE, body="Filed by hand meanwhile.", user="acme")
        self.card(key, tri.now() + 1)
        tpub.publish()
        p = fb.problems_read()[key]
        self.assertEqual((len(self.hub.creates()), self.hub.comments), (1, {}))  # neither a second issue nor a comment
        self.assertEqual((p["draft"]["target"].get("action"), p["draft"]["target"].get("issue")), ("comment", n))
        (w,) = tpub.waiting_rows()
        self.assertEqual((w["key"], w["why"], w["target"]["action"]), (key, "retry", "comment"))

    def test_an_assistants_comment_is_never_retried_where_the_gate_says_a_new_issue(self):
        key = self.proved()
        n = self.hub.add("The settings page forgets its scroll position", body="A different problem.", user="acme")
        with tpub.rows_lock(False) as ps:  # the space's Assistant drafted a comment on #n, which isn't this problem
            dr = ps[key]["draft"]
            ps[key] = {**ps[key], "draft": {"rev": dr["rev"] + 1, "title": "", "body": "Seen here too.",
                                            "target": {"repo": dr["target"]["repo"], "action": "comment", "issue": n}}}
        self.card(key, tri.now() + 1)
        tpub.publish()
        p = fb.problems_read()[key]
        self.assertEqual((len(self.hub.creates()), self.hub.comments), (1, {}))  # nothing on #n, no second issue
        self.assertEqual(p["draft"]["target"].get("action"), "create")
        (w,) = tpub.waiting_rows()
        self.assertEqual((w["key"], w["why"], w["target"]["action"]), (key, "retry", "create"))

    def test_the_pages_check_again_proves_it_too_and_says_where_to_answer(self):
        key = self.lose_one()
        self.age(key)
        self.caller = None
        with mock.patch.object(tpub.fpost, "gh", lambda args, body=None: self.hub(["gh", *args])):
            data, words = tpub.fpost.reconcile(key)
        self.assertEqual((data["why"], data.get("absent")), ("unsure", True))
        self.assertIn("asks the person again on its own card", words)
        self.assertEqual(self.post(key)["err"], self.GH_ERR)
        self.assertEqual([w["why"] for w in tpub.waiting_rows()], ["retry"])


class BatchYes(Triaged):
    """The backlog's one batch yes (docs/specs/issue-loop.md, "The backlog"): the service keeps one row per ticked draft,
    each bound to its revision and text and marked with the batch's hash. The publisher posts them one at a time, two
    seconds apart, under GitHub's documented limits instead of Triage's 10 an hour, still through the gate, the
    privacy check and the receipts."""

    def hold(self, n, details="Seen in the chat: it shows no quote."):
        keys = []
        for i in range(n):
            line = DISTINCT[i]
            keys.append(self.report(line=line, details=details))
            self.report(line=line, caller=OTHER, details=details, fix=f"Show quote {chr(97 + i) * 2} above the reply")  # waits: sp2's fix
        out = tpub.publish()
        self.assertEqual((out["posted"], out["waits"]), (0, n), out)
        return keys

    def batch_yes(self, keys, batch="b" * 64):
        """the service's rows for one batch Yes (service/triage.ts answerBatch), on each draft's text now"""
        self.yes_rows(keys, {"from": "batch", "batch": batch})

    def yes_rows(self, keys, mark):
        """the service's yes rows, one per draft on its text now, each with `mark` (where it was given)"""
        rows = []
        for key in keys:
            dr = fb.problems_read()[key]["draft"]
            h = tri.yes_hash(dr["target"], dr["title"], tpub.fpost.shown(dr["body"]))
            rows.append({"kind": "draft", "repo": REPO, "key": key, "rev": dr["rev"], "hash": h, "at": 1, "by": "app", **mark})
        with open(tri.YES, "w") as f:
            json.dump({"yes": rows}, f)

    def test_a_held_drafts_own_yes_in_the_backlog_review_posts_at_the_batchs_pace(self):
        # the person posted the batch, then answered the held drafts one by one in the same review: they go now too,
        # two seconds apart, once each, with their receipts, not 10 an hour
        keys = self.hold(12)
        self.yes_rows(keys, {"from": "backlog"})
        out = tpub.publish()
        self.assertEqual((out["posted"], len(self.hub.creates())), (12, 12), out)
        self.assertNotIn("why", out)
        self.assertEqual(len(self.slept), 11)
        self.assertTrue(all(0 < ms <= tgh.APART_MS for ms in self.slept))
        self.assertEqual(len(self.record()["repos"][REPO]["receipts"]), 12)
        self.assertEqual(tpub.publish()["posted"], 0)
        self.assertEqual(len(self.hub.creates()), 12)
        self.assertEqual(len(self.gh_state()["bulk"][REPO.lower()]), 12)  # counted in the batch's ceiling

    def test_an_everyday_single_yes_keeps_triages_cap(self):
        keys = self.hold(12)
        self.yes_rows(keys, {"from": "card"})  # each on its own card in Needs you, or the Feedback page's Post it
        out = tpub.publish()
        self.assertEqual(len(self.hub.creates()), 10, out)
        self.assertIn("Triage's pace", out["why"])

    def test_a_privacy_held_draft_posts_only_on_its_own_backlog_yes(self):
        # the batch's yes never takes it past the privacy check; the person's own Yes on its exact text does, at the
        # batch's pace when given in the review
        (key,) = self.hold(1, details="Jane saw it at 192.168.1.20.")
        self.batch_yes([key])
        self.assertEqual((tpub.publish()["posted"], self.hub.writes()), (0, []))
        self.yes_rows([key], {"from": "backlog"})
        self.assertEqual(tpub.publish()["posted"], 1)
        self.assertEqual(len(self.gh_state()["bulk"][REPO.lower()]), 1)

    def legacy(self, after_batch_ms):
        """a batch Yes for one draft at T0, then 12 single Yeses kept before rows said where (no `from`)"""
        T0 = 10 * tri.BACKLOG_MS
        first, *keys = self.hold(13)
        self.yes_rows(keys, {})
        with open(tri.YES) as f:
            rows = [{**y, "at": T0 + after_batch_ms} for y in json.load(f)["yes"]]
        self.batch_yes([first])
        with open(tri.YES) as f:
            batch = [{**y, "at": T0} for y in json.load(f)["yes"]]
        with open(tri.YES, "w") as f:
            json.dump({"yes": batch + rows}, f)

    def test_an_older_yes_given_in_the_hour_after_post_all_goes_with_the_batch(self):
        self.legacy(5 * 60_000)  # answered one by one in the review, minutes after Post all
        self.assertEqual(tpub.publish()["posted"], 13)

    def test_an_older_yes_before_the_batch_keeps_triages_cap(self):
        self.legacy(-60_000)  # before the batch's Yes: a card in Needs you, or the Feedback page
        out = tpub.publish()
        self.assertEqual(len(self.hub.creates()), 11, out)  # the batch's one, and Triage's 10 an hour
        self.assertIn("Triage's pace", out["why"])

    def test_an_older_yes_long_after_the_batch_keeps_triages_cap(self):
        self.legacy(tri.BACKLOG_MS + 1)
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 11)

    def test_a_yes_with_no_from_and_no_batch_at_all_keeps_triages_cap(self):
        keys = self.hold(12)
        self.yes_rows(keys, {})  # an older everyday yes (the Feedback page's Post it)
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 10)

    def gh_state(self):
        with open(tgh.STATE) as f:
            return json.load(f)

    def test_the_waiting_rows_say_which_may_go_in_the_batch(self):
        (ok,) = self.hold(1)
        self.report(line="Jane's bubble misses its quote", details="Jane saw it at 192.168.1.20.")
        self.assertEqual(tpub.publish()["posted"], 0)  # drafted, held by the privacy check
        rows = {w["key"]: w for w in tpub.waiting_rows()}
        self.assertEqual((rows[ok]["batch"], rows[ok].get("found")), (True, None))
        (priv,) = [k for k in rows if k != ok]
        self.assertFalse(rows[priv]["batch"])
        self.assertTrue(rows[priv]["found"])

    def test_a_batch_posts_past_the_hourly_cap_two_seconds_apart_and_never_twice(self):
        keys = self.hold(12)
        self.batch_yes(keys)
        out = tpub.publish()
        self.assertEqual((out["posted"], len(self.hub.creates())), (12, 12), out)
        self.assertNotIn("why", out)
        self.assertTrue(self.slept and all(0 < ms <= tgh.APART_MS for ms in self.slept))
        self.assertEqual(len(self.slept), 11)  # every create after the first waited its gap
        for key in keys:
            self.assertEqual(fb.problems_read()[key]["state"], "filed")
        self.assertEqual(len(self.record()["repos"][REPO]["receipts"]), 12)
        self.assertEqual(tpub.publish()["posted"], 0)
        self.assertEqual(len(self.hub.creates()), 12)

    def test_a_plain_yes_still_keeps_triages_cap(self):
        keys = self.hold(12)
        self.batch_yes(keys)
        with open(tri.YES) as f:
            rows = json.load(f)["yes"]
        with open(tri.YES, "w") as f:
            json.dump({"yes": [{**{k: v for k, v in y.items() if k != "batch"}, "from": "card"} for y in rows]}, f)
        tpub.publish()
        self.assertEqual(len(self.hub.creates()), 10)

    def test_the_batch_stops_at_its_own_hourly_ceiling(self):
        keys = self.hold(6)
        self.batch_yes(keys)
        with mock.patch.object(tgh, "BULK_HOUR", 4):
            out = tpub.publish()
        self.assertEqual(len(self.hub.creates()), 4, out)
        self.assertIn("why", out)

    def test_a_privacy_failure_never_posts_whatever_the_batch_says(self):
        (key,) = self.hold(1, details="Jane saw it at 192.168.1.20.")
        self.batch_yes([key])
        self.assertEqual((tpub.publish()["posted"], self.hub.writes()), (0, []))
        self.assertEqual([(w["key"], w["batch"]) for w in tpub.waiting_rows()], [(key, False)])  # back on its own card

    def test_a_draft_changed_after_the_batch_yes_waits_again(self):
        a, b = self.hold(2)
        self.batch_yes([a, b])
        self.report(line=DISTINCT[1], caller=OTHER, fix="Show quote bb above it, changed after the yes")
        out = tpub.publish()
        self.assertEqual(out["posted"], 1, out)
        self.assertEqual(fb.problems_read()[a]["state"], "filed")
        self.assertEqual([w["key"] for w in tpub.waiting_rows()], [b])

    def test_a_word_denied_during_the_pass_stops_the_next_batch_post(self):
        a, b = self.hold(2)
        self.batch_yes([a, b])
        base, reads = tri.ctx_for, []

        def ctx(folder, repo, d=None):
            reads.append(1)
            c = base(folder, repo, d)
            if len(reads) > 2:  # after the pass's own read and the first post's, a daily read adds b's words
                c = {**c, "deny": {**c["deny"], "words": c["deny"]["words"] + ["chosen theme"]}}
            return c
        with mock.patch.object(tri, "ctx_for", ctx):
            out = tpub.publish()
        self.assertEqual((out["posted"], len(self.hub.creates())), (1, 1), out)
        self.assertEqual(fb.problems_read()[a]["state"], "filed")
        self.assertEqual([(w["key"], w["batch"]) for w in tpub.waiting_rows()], [])  # the deny list is back as it was

    def test_a_copy_decided_on_its_own_machine_never_posts_after_a_batch_yes(self):
        there = os.path.join(self.dir, "there.json")
        with open(there, "w") as f:
            json.dump({"vm-b": [{"id": "b1", "line": "Search misses archived spaces", "details": "From the other machine.", "space": "sp1"},
                                {"id": "b2", "line": "The tab bar hides the last tab", "details": "From the other machine.", "space": "sp1"}]}, f)
        tpub.publish(there)
        rows = []
        with tri.record() as d:
            for key in ("vm-b:b1", "vm-b:b2"):
                dr = d["copies"][key]["draft"]
                rows.append({"kind": "draft", "repo": REPO, "key": key, "rev": dr["rev"], "at": 1, "by": "app", "batch": "b" * 64,
                             "hash": tri.yes_hash(dr["target"], dr["title"], tpub.fpost.shown(dr["body"]))})
            d["copies"]["vm-b:b1"]["there_done"] = True  # declined on vm-b after the batch's yes
        with open(tri.YES, "w") as f:
            json.dump({"yes": rows}, f)
        tpub.publish()
        made = self.hub.creates()
        self.assertEqual(len(made), 1, made)
        self.assertNotIn("archived spaces", json.dumps(made))
        self.assertNotIn("post", self.record()["copies"]["vm-b:b1"])

    def test_a_full_batch_ceiling_leaves_everyday_posts_going(self):
        keys = self.hold(2)
        self.batch_yes(keys)
        own = self.report(line="The send button stays grey after a paste")  # Triage posts this one by itself
        with mock.patch.object(tgh, "BULK_HOUR", 0):
            out = tpub.publish()
        self.assertEqual(len(self.hub.creates()), 1, out)
        self.assertEqual(fb.problems_read()[own]["state"], "filed")
        self.assertIn("batch's pace", out["why"])

    def test_the_batch_ceiling_counts_every_repo(self):
        t = tgh.now()
        d = {"creates": {"a/x": [t, t]}, "bulk": {"b/y": [t, t, t], "c/z": [t - tgh.HOUR_MS - 1]}}
        self.assertEqual(tgh.bulk_left(d, "c/z"), tgh.BULK_HOUR - 5)

    def test_a_pass_with_its_time_up_stops_and_says_more(self):
        keys = self.hold(6)
        self.batch_yes(keys)
        clock = [tpub.now()]
        with mock.patch.object(tpub, "now", lambda: clock[0]), \
                mock.patch.object(tgh, "sleep", lambda ms: (self.slept.append(ms), clock.__setitem__(0, clock[0] + 2500))):
            out = tpub.publish(for_s=5)
        self.assertTrue(out.get("more"), out)
        self.assertLess(out["posted"], 6)
        self.assertGreater(out["posted"], 0)
        out = tpub.publish()
        self.assertEqual(len(self.hub.creates()), 6, out)


class CheckoutSpace(Triaged):
    """The space a repo's schedule runs in, with no caller (a plain terminal over ssh, the service): the deepest space
    around the checkout wins, so Everything's home folder, which holds every repo, never makes it ask "Which space?"."""

    def spaces(self, *rows):
        for target, name, value in [(launch, "space_for_folder", REAL_SPACE_FOR), (launch, "core_spaces", lambda: [dict(r) for r in rows]),
                                    (launch, "default_space", mock.Mock(side_effect=tri.Fail("Which space? Pass --space")))]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_nested_space_folders_the_deepest_wins(self):
        home, sub = os.path.dirname(self.folder), os.path.join(self.folder, "docs")
        os.makedirs(sub)
        self.spaces({"id": "home", "folder": home}, {"id": "sp1", "folder": self.folder}, {"id": "sp3", "folder": sub})
        self.assertEqual(tri.checkout_space(self.folder), "sp1")  # two inside it, one is the checkout itself
        self.spaces({"id": "home", "folder": home}, {"id": "root", "folder": "/"}, {"id": "sp1", "folder": self.folder})
        self.assertEqual(tri.checkout_space(self.folder), "sp1")
        self.spaces({"id": "home", "folder": home}, {"id": "root", "folder": "/"})
        self.assertEqual(tri.checkout_space(self.folder), "home")  # only spaces around it: the closest
        self.spaces({"id": "sp9", "folder": self.folder}, {"id": "sp1", "folder": self.folder})
        self.assertEqual(tri.checkout_space(self.folder), "sp1")  # equally close: the first by id, as the service picks
        self.assertEqual(tri.checkout_space(self.folder, "sp9"), "sp9")  # named: that one

    def test_no_space_says_what_to_do(self):
        self.spaces()
        with self.assertRaises(tri.Fail) as e:
            tri.checkout_space(self.folder)
        self.assertIn("New space", str(e.exception))

    def test_a_level_saved_with_no_schedule_makes_it_in_the_deepest_space(self):
        # the case found live: level=score saved, its schedule never made (Which space?); the next save makes it
        with store.Store(store.locate(self.folder)) as s:
            s.data["automations"] = [a for a in s.data.get("automations") or [] if not isinstance(a.get("triage"), dict)]
        self.assertIsNone(self.schedule())
        self.spaces({"id": "home", "folder": os.path.dirname(self.folder)}, {"id": "sp1", "folder": self.folder}, {"id": "sp3", "folder": os.path.join(self.folder, "x")})
        code, out = self.triage("set", "level", "score")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.schedule()["space"], "sp1")


class StaleReports(Triaged):
    """#428: a finding whose reports came from code older than a fix on main waits as "may be fixed already" instead of
    being filed as a live bug. The throwaway checkout is a real git repo: each test commits to its main."""

    def setUp(self):
        super().setUp()
        self.build = self.git("rev-parse", "HEAD")  # the installed build: the repo's first commit
        self.role = "serving"
        for target, name, value in [(stale, "installed", lambda: {"version": "3.2.24", "build": self.build}),
                                    (stale, "role", lambda: self.role)]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def git(self, *a, at=None):
        env = {**os.environ, **({"GIT_COMMITTER_DATE": f"@{at // 1000} +0000", "GIT_AUTHOR_DATE": f"@{at // 1000} +0000"} if at else {})}
        r = subprocess.run(["git", "-C", self.folder, *a], check=True, capture_output=True, text=True, env=env)
        return r.stdout.strip()

    def commit(self, subject, path="notes.md", at=None):
        """A commit on main that changes one file. -> its full hash"""
        full = os.path.join(self.folder, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a") as f:
            f.write(subject + "\n")
        self.git("add", path)
        self.git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", subject, at=at)
        return self.git("rev-parse", "HEAD")

    def body(self):
        return tpub.fpost.shown(self.hub.issues[max(self.hub.issues)]["body"])

    # ---- every report records where it came from -------------------------------------------------

    def test_a_report_keeps_when_the_machines_role_and_the_code_it_ran_on(self):
        start = self.build
        self.commit("Later work on main")
        self.git("branch", "task/x", start)
        wt = os.path.join(self.dir, "wt")
        self.git("worktree", "add", "-q", wt, "task/x")
        here = os.getcwd()
        os.chdir(wt)  # a task working on the repo findings go to: its branch's base is kept
        self.addCleanup(os.chdir, here)
        self.role = "linked"
        key = self.report()
        (r,) = fb.problems_read()[key]["reports"]
        self.assertEqual({k: r[k] for k in ("role", "version", "build", "base")},
                         {"role": "linked", "version": "3.2.24", "build": self.build, "base": start})
        self.assertIsInstance(r["at"], int)
        self.assertIn(r["role"], ("serving", "linked"))  # a role, never the machine's name
        os.chdir(self.dir)  # not a checkout of the repo: no base, the rest still kept
        self.role = "serving"
        k2 = self.report(line="Search misses archived spaces")
        (r2,) = fb.problems_read()[k2]["reports"]
        self.assertNotIn("base", r2)
        self.assertEqual(r2["role"], "serving")

    def test_the_body_says_when_and_on_what_it_was_reported_in_plain_words(self):
        key = self.report()
        self.report()
        out = tpub.publish()
        self.assertEqual(out["posted"], 1, out)  # it posts by itself: the line passes the privacy check
        body = self.body()
        day = stale.day(fb.problems_read()[key]["reports"][0]["at"])
        self.assertIn(f"## Reported\n\nReported {day}, 2 times, on Shepherdr 3.2.24, built from main as of "
                      f"{stale.commit_day(self.folder, self.build)}, on the serving machine (the last one's).", body)
        self.assertIsNone(re.search(r"[0-9a-f]{7,}", body.split("<!--")[0]))  # a commit by its day, never its hash
        self.assertNotIn("## Shepherdr", body)
        old = {"line": "An older row", "at": 1764000000000}  # an older record: no version kept
        self.assertTrue(stale.reported_words(old).startswith(f"Reported {stale.day(1764000000000)}, on a Shepherdr version not recorded"))

    # ---- likely fixed: it waits ------------------------------------------------------------------

    def test_a_report_from_before_a_fix_waits_and_one_from_after_is_filed(self):
        key = self.report()  # made on the first commit
        fix = self.commit("Reply bubbles quote the message they answer")
        out = tpub.publish()
        self.assertEqual((out["posted"], out.get("fixed")), (0, 1), out)
        self.assertEqual(self.hub.writes(), [])
        held = self.record()["repos"][REPO.lower()]["maybe_fixed"][key]
        self.assertEqual((held["short"], held["why"], held["live"]), (fix[:8], "names the same problem", False))
        self.assertEqual(stale.label(held), f"may be fixed already · {fix[:8]} Reply bubbles quote the message they answer")
        self.assertEqual(tpub.waiting_rows(), [])  # no card: nothing to answer
        self.assertIn("May be fixed already, not filed: " + LINE, tri.digest_text(self.folder, REPO, tri.ctx_for(self.folder, REPO)))
        self.build = fix  # installed since; reported again from code that has the fix: it's live, filed as before
        self.report()
        out = tpub.publish()
        self.assertEqual(out["posted"], 1, out)
        self.assertNotIn("maybe_fixed", self.record()["repos"][REPO.lower()])

    def test_an_unrelated_commit_holds_nothing_back(self):
        self.report()
        self.commit("Settings page spacing on phones")
        self.commit("Reply to the person faster", path="web/src/chat.tsx")  # one shared word is no fix
        self.assertEqual(tpub.publish()["posted"], 1)

    def test_a_commit_that_touched_a_file_the_report_names(self):
        key = self.report(details="The quote is built in web/src/reply.tsx and comes out empty.")
        fix = self.commit("Reply quote: the bubble keeps it", path="web/src/reply.tsx")
        out = tpub.publish()
        self.assertEqual((out["posted"], out.get("fixed")), (0, 1), out)
        self.assertEqual(self.record()["repos"][REPO.lower()]["maybe_fixed"][key]["why"], "touched web/src/reply.tsx")
        self.assertEqual(self.record()["repos"][REPO.lower()]["maybe_fixed"][key]["short"], fix[:8])

    def test_an_older_record_without_its_code_is_judged_by_its_time(self):
        t = 1764000000000
        self.commit("Reply bubbles quote the message they answer", at=t - 3600000)  # before the report: it didn't fix it
        self.seed({"a1": {"id": "a1", "line": LINE, "state": "found", "space": "sp1", "at": t, "details": "Seen in the chat.",
                          "sources": {"line": "sp1", "details": "sp1"}, "reports": [{"at": t, "space": "sp1"}]}})
        self.assertEqual(stale.held(fb.problems_read(), self.folder), {})
        self.commit("Reply bubble: show which message it answers", at=t + 3600000)  # after it: may be fixed
        self.assertEqual(list(stale.held(fb.problems_read(), self.folder)), ["a1"])

    def test_the_persons_own_yes_on_its_card_still_posts_it(self):
        key = self.report(caller=OTHER)  # another space's: it waits for the app's yes
        self.commit("Reply bubbles quote the message they answer")
        self.assertEqual(tpub.publish().get("fixed"), 1)  # the row says it may be fixed already
        self.app_yes(key)  # the person files it anyway: their yes after that posts it
        self.assertEqual(tpub.publish()["posted"], 1)

    def test_a_yes_from_before_the_hold_doesnt_post_it(self):
        key = self.report(caller=OTHER)
        tpub.publish()
        self.app_yes(key)  # given while nothing said it may be fixed
        self.commit("Reply bubbles quote the message they answer")
        out = tpub.publish()
        self.assertEqual((out["posted"], out.get("fixed")), (0, 1), out)

    def test_another_machines_report_times_come_in_without_its_words_or_spaces(self):
        there = os.path.join(self.dir, "there.json")
        with open(there, "w") as f:
            json.dump({"vm-b": [{"id": "b1", "line": "Search misses archived spaces", "space": "sp1", "reports": [
                {"at": 1764000000000, "space": "sp1", "line": "Search misses archived spaces", "details": "From vm-b.",
                 "machine": "vm-b", "role": "linked", "version": "3.2.21", "build": self.build}]}]}, f)
        tpub.publish(there)
        c = self.record()["copies"]["vm-b:b1"]
        self.assertEqual(c["reports"], [{"at": 1764000000000, "role": "linked", "version": "3.2.21", "build": self.build}])
        self.assertIn("on Shepherdr 3.2.21", c["draft"]["body"])

    # ---- the sweep: read only --------------------------------------------------------------------

    def test_the_sweep_lists_open_issues_whose_reports_predate_a_fix_and_posts_nothing(self):
        key = self.report(line="Search misses archived spaces", details="Seen in the search box.", fix="Search them too")
        self.assertEqual(tpub.publish()["posted"], 1)
        n = max(self.hub.issues)
        self.hub.add("Odd wording", body="By a person.")  # no reports: never listed
        fix = self.commit(f"Fix #{n}: search reads every space")
        self.hub.calls.clear()
        code, out = self.triage("stale", "--json")
        self.assertEqual(code, 0, out)
        (row,) = json.loads(out)
        self.assertEqual((row["number"], row["commit"]["short"], row["commit"]["why"]), (n, fix[:8], "names its issue"))
        self.assertEqual(row["last"], fb.problems_read()[key]["reports"][-1]["at"])
        self.assertEqual(self.hub.writes(), [])
        self.assertIn(f"may be fixed already · {fix[:8]}", self.triage("stale")[1])

    def test_the_sweep_uses_a_copys_saved_history_and_says_when_it_is_partial(self):
        n = self.hub.add("Search misses archived spaces")
        t = 1764000000000
        with tri.record() as d:  # another machine's finding, filed: its times kept on the copy, no --there given
            d.setdefault("copies", {})["vm-b:b1"] = {"id": "vm-b:b1", "line": "Search misses archived spaces", "count": 7,
                                                     "receipt": {"repo": REPO, "number": n}, "reports": [{"at": t}]}
        self.commit(f"Fix #{n}: search reads every space")
        (row,) = json.loads(self.triage("stale", "--json")[1])
        self.assertEqual((row["number"], row["reports"], row["count"], row["partial"]), (n, 1, 7, True))
        self.assertIn("(1 dated of 7: the rest have no time, check them)", self.triage("stale")[1])

    # ---- the review's cases ------------------------------------------------------------------------

    def test_a_fix_merged_since_the_last_fetch_counts(self):
        remote = os.path.join(self.dir, "remote.git")
        subprocess.run(["git", "clone", "-q", "--bare", self.folder, remote], check=True, capture_output=True)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        other = os.path.join(self.dir, "other")
        subprocess.run(["git", "clone", "-q", remote, other], check=True, capture_output=True)
        with open(os.path.join(other, "notes.md"), "w") as f:
            f.write("fix\n")
        for a in (["add", "notes.md"], ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m",
                                       "Reply bubbles quote the message they answer"], ["push", "-q", "origin", "main"]):
            subprocess.run(["git", "-C", other, *a], check=True, capture_output=True)
        fix = subprocess.run(["git", "-C", other, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        key = self.report()
        with mock.patch.object(stale, "fetch", lambda folder: REAL_FETCH(folder, remote)):
            out = tpub.publish()
        self.assertEqual((out["posted"], out.get("fixed")), (0, 1), out)
        self.assertEqual(self.record()["repos"][REPO.lower()]["maybe_fixed"][key]["short"], fix[:8])
        self.assertEqual((self.git("rev-parse", "origin/main"), self.git("rev-parse", "main")), (fix, self.build))  # only origin/main moved

    def test_a_report_from_code_with_the_fix_keeps_it_live_even_when_an_older_checkout_reports_later(self):
        old = self.build
        self.build = self.commit("Reply bubbles quote the message they answer")
        self.report()  # made on code that has the fix: it still happens
        self.build = old
        self.report()  # then again from an older install
        self.assertEqual(tpub.publish()["posted"], 1)

    def test_another_machines_joined_report_from_code_with_the_fix_keeps_it_live(self):
        self.report()  # here, before the fix
        fix = self.commit("Reply bubbles quote the message they answer")
        there = os.path.join(self.dir, "there.json")
        with open(there, "w") as f:
            json.dump({"vm-b": [{"id": "b1", "line": LINE, "reports": [{"at": tri.now() + 1000, "build": fix}]}]}, f)
        out = tpub.publish(there)
        self.assertTrue(self.record()["copies"]["vm-b:b1"].get("joined"))
        self.assertEqual(out["posted"], 1, out)

    def test_a_report_with_only_its_version_is_judged_from_that_release(self):
        self.git("tag", "v3.2.21")
        fix = self.commit("Reply bubbles quote the message they answer", at=tri.now() - 3600000)  # an hour before the report
        self.git("tag", "v3.2.24")
        os.chdir(self.dir)  # not a task on the repo: no base either
        self.addCleanup(os.chdir, os.path.dirname(os.path.abspath(__file__)))
        with mock.patch.object(stale, "installed", lambda: {"version": "3.2.21"}):  # an install from a release keeps no build
            key = self.report()
        self.assertNotIn("build", fb.problems_read()[key]["reports"][0])
        out = tpub.publish()
        self.assertEqual((out["posted"], out.get("fixed")), (0, 1), out)
        self.assertEqual(self.record()["repos"][REPO.lower()]["maybe_fixed"][key]["short"], fix[:8])

    def test_a_held_finding_shows_no_card_after_an_ordinary_one(self):
        card = self.report(line="Search misses archived spaces", caller=OTHER)  # waits for the app's yes
        key = self.report(caller=OTHER)
        self.commit("Reply bubbles quote the message they answer")
        tpub.publish()
        self.assertIn(key, self.record()["repos"][REPO.lower()]["maybe_fixed"])
        self.assertEqual([r["key"] for r in tpub.waiting_rows()], [card])

    def test_the_digest_shows_a_held_title_only_when_it_passes_the_privacy_check(self):
        self.report(line="Jane's reply bubble doesn't show which message it answers", caller=OTHER)
        self.commit("Reply bubbles quote the message they answer")
        self.assertEqual(tpub.publish().get("fixed"), 1)
        text = tri.digest_text(self.folder, REPO, tri.ctx_for(self.folder, REPO))
        self.assertNotIn("Jane", text)
        self.assertIn("May be fixed already, not filed: one finding (its words wait for your check)", text)

    def test_an_ssh_remote_keeps_the_tasks_base(self):
        self.git("remote", "set-url", "origin", f"git@github.com:{REPO}.git")
        self.assertEqual(stale.task_base(self.folder, REPO), self.build)


if __name__ == "__main__":
    unittest.main()
