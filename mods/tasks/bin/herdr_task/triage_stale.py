"""Stale reports (dmalis/shepherdr#428, fork/specs/issue-loop.md, "2. File"): a finding whose reports all came from code
older than a fix on main is not filed as a live bug.

- **Every report records** where it came from, in words fit for a public repo: when (`at`), the machine's role
  (`serving` or `linked`, never its name), the installed Shepherdr's version and build commit, and, when the reporter
  works in a checkout of the repo findings go to, the commit its branch is based on (`base`). `provenance()`.
- **Before a finding is filed,** the publisher checks its newest report against the repo's main: a commit main has and
  the report's code didn't (after its build and base, or after its time when neither is known) that names the
  finding's issue, names the same problem (its line's telling words in the commit's subject) or touched a file the
  finding names. `held()`. Such a finding waits as "may be fixed already · <commit>": no card, no post. A newer report
  from code that already has that commit makes it live again, and it is filed as before.
- **The issue body says** when and on what it was reported, in plain words (`reported_words()`): dates and versions
  only, never a commit hash (the privacy check can't tell a hash from a name).
- **The sweep** (`herdr-task triage stale`, read only): the repo's open issues whose reports all predate a fix on main,
  with the evidence. It posts and closes nothing.

Reads git only: nothing here writes the feedback record, Triage's record or GitHub."""

import calendar
import json
import os
import re
import subprocess
import time

from . import feedback as fbm
from .base import APP_HOME, HOME, SHARE

SHA = re.compile(r"[0-9a-f]{40}")
LOG_MAX = 600             # commits read since a report's base: older ones are long installed
GIT_S = 10
# A path a finding names: a file in the repo, with its folders or alone (alone only when one tracked file has that name)
PATH = re.compile(r"(?<![\w.-])((?:[\w.-]+/)*[\w-]+\.(?:py|ts|tsx|js|mjs|md|json|sh|css|html|toml|ya?ml))(?![\w-])")
# words that say nothing about which problem it is, in this repo's findings and commits
GENERIC = set("""shepherdr herdr task tasks agent agents assistant when after before into from with without than they them
still only even also just every each some more less make makes made does doesnt dont shows show says said gets sees seen
would should could because which whose there here what then this their about like same other another again once never
work works working used uses using fails fail failed fix fixes fixed wrong instead right also first last now""".split())


# ---- what a report records ------------------------------------------------------------------

def installed():
    """The install's record: {version, build} (feedback.shepherdr_version's places; build: its commit, when known)."""
    for p in (os.path.join(SHARE, "installed.json"), os.path.join(HOME, ".local", "share", "shepherdr", "installed.json"),
              os.path.join(APP_HOME, "data", "shepherdr", "installed.json")):
        try:
            with open(p) as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("version"):
            b = str(d.get("build") or "")
            return {"version": str(d["version"]), **({"build": b} if SHA.fullmatch(b) else {})}
    return {}


def role():
    """"serving" on the machine that serves the web app, else "linked": never the machine's name."""
    try:
        from .home import main_here
        return "serving" if main_here() else "linked"
    except Exception:  # noqa: BLE001  (can't tell: no role kept)
        return None


def _git(folder, *args):
    try:
        r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, timeout=GIT_S)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def task_base(cwd, repo):
    """The commit the reporter's branch is based on (its merge base with main), when cwd is a checkout of the repo
    findings go to (a task on Shepherdr itself reads its skills and scripts from there); else None."""
    if not cwd or not repo:
        return None
    url = (_git(cwd, "remote", "get-url", "origin") or "").strip()
    if not url or (fbm.repo_of(url) or "").lower() != repo.lower():
        return None
    for ref in ("origin/main", "main"):
        sha = (_git(cwd, "merge-base", "HEAD", ref) or "").strip()
        if SHA.fullmatch(sha):
            return sha
    return None


def provenance(d=None, cwd=None):
    """What a new report keeps of where it came from: {role, version, build, base}, the ones known."""
    inst = installed()
    try:
        base = task_base(cwd or os.getcwd(), fbm.feedback_repo(d))
    except OSError:
        base = None
    out = {"role": role(), "version": inst.get("version") or fbm.shepherdr_version(), "build": inst.get("build"), "base": base}
    return {k: v for k, v in out.items() if v and v != "unknown"}


def reports_of(p):
    """A finding's reports, oldest first: the ones kept, else one at the row's own time (an older record)."""
    rs = sorted((r for r in p.get("reports") or [] if isinstance(r, dict) and r.get("at")), key=lambda r: r["at"])
    return rs or ([{"at": p["at"]}] if p.get("at") else [])


def slim(reports):
    """Another machine's reports as Triage's copy keeps them: when and on what, nothing else (no space, no words)."""
    keep = ("at", "role", "version", "build", "base")
    return [{k: r[k] for k in keep if r.get(k)} for r in reports if isinstance(r, dict) and r.get("at")]


# ---- the body's line ------------------------------------------------------------------------

def day(ms):
    return time.strftime("%Y-%m-%d", time.localtime(int(ms) / 1000))


def commit_day(folder, sha):
    out = (_git(folder, "log", "-1", "--format=%ct", sha) or "").strip() if folder and sha else ""
    return day(int(out) * 1000) if out.isdigit() else None


def reported_words(p, folder=None):
    """"Reported 2026-11-24 on Shepherdr 3.2.22, built from main as of 2026-11-23, on a linked machine.": when and on
    what, in plain words; several reports say their span and how many. A commit is named by its day only."""
    rs = reports_of(p)
    if not rs:
        return "Reported on a day not recorded."
    first, last = rs[0], rs[-1]
    n = max(len(rs), int(p.get("count") or 0))
    when = day(first["at"]) if day(first["at"]) == day(last["at"]) else f"{day(first['at'])} to {day(last['at'])}"
    s = f"Reported {when}" + (f", {n} times" if n > 1 else "")
    on = []
    if last.get("version"):
        built = commit_day(folder, last.get("build"))
        on.append(f"on Shepherdr {last['version']}" + (f", built from main as of {built}" if built else ""))
    based = commit_day(folder, last.get("base"))
    if based:
        on.append(f"in a task based on main as of {based}")
    where = {"serving": "on the serving machine", "linked": "on a linked machine"}.get(last.get("role") or "")
    if not where and p.get("_copy"):
        where = "on a linked machine"  # a copy is another machine's finding: never the serving one's
    if where:
        on.append(where)
    if not last.get("version"):
        on.insert(0, "on a Shepherdr version not recorded")
    return s + (", " + ", ".join(on) if on else "") + ("." if n <= 1 else " (the last one's).")


# ---- the check against main -----------------------------------------------------------------

def stems(text):
    """A text's telling words, cut to their first six letters (review, reviewed and reviews meet)."""
    return {w[:6] for w in fbm.words_of(text) if len(w) >= 4 and w not in GENERIC and not w.isdigit()}


class Main:
    """The repo's main as one checkout sees it, read once per pass: its tracked files, and each base's commits since."""

    def __init__(self, folder):
        self.folder = folder
        self.refs = [r for r in ("origin/main", "main") if (_git(folder, "rev-parse", "--verify", "-q", r + "^{commit}") or "").strip()]
        self.files = [f for f in (_git(folder, "ls-files", "-z") or "").split("\0") if f]
        self._since, self._has = {}, {}
        self.build = installed().get("build")

    def has(self, sha):
        if sha not in self._has:
            self._has[sha] = bool(SHA.fullmatch(str(sha or ""))) and _git(self.folder, "cat-file", "-e", f"{sha}^{{commit}}") is not None
        return self._has[sha]

    def contains(self, older, newer):
        return bool(older and newer and self.has(older) and self.has(newer)
                    and _git(self.folder, "merge-base", "--is-ancestor", older, newer) is not None)

    def since(self, report):
        """The commits main has and the report's code didn't: after its build and its base (the older of the two, since
        a task reads its scripts from its branch and runs the installed build), else after its time. -> [commit]"""
        shas = [s for s in (report.get("build"), report.get("base")) if self.has(s)]
        if len(shas) == 2 and shas[0] != shas[1]:
            mb = (_git(self.folder, "merge-base", *shas) or "").strip()
            shas = [mb] if SHA.fullmatch(mb) else shas[:1]
        key = shas[0] if shas else f"@{int(report.get('at') or 0) // 1000}"
        if key not in self._since:
            self._since[key] = self._log(["^" + shas[0]] if shas else [f"--since=@{int(report.get('at') or 0) // 1000}"])
        return self._since[key]

    def _log(self, limit):
        if not self.refs:
            return []
        out = _git(self.folder, "log", "--no-merges", f"-n{LOG_MAX}", "--format=%x1e%H%x1f%ct%x1f%s%x1f%b%x1f",
                   "--name-only", *self.refs, *limit) or ""
        rows = []
        for chunk in out.split("\x1e")[1:]:
            parts = chunk.split("\x1f")
            if len(parts) < 5:
                continue
            rows.append({"sha": parts[0], "at": int(parts[1]) * 1000 if parts[1].isdigit() else 0, "subject": parts[2],
                         "body": parts[3], "files": [f for f in parts[4].split("\n") if f.strip()]})
        return rows

    def named_paths(self, text):
        """The tracked files a finding's words name (a bare name only when one tracked file has it)."""
        out = set()
        for m in PATH.findall(str(text or "")):
            m = m[2:] if m.startswith("./") else m
            hits = [f for f in self.files if f == m or f.endswith("/" + m) or m.endswith("/" + f)]
            if hits and ("/" in m or len(hits) == 1):
                out.update(hits)
        return out


def evidence(p, main, issue=None):
    """The commit on main that likely fixed this finding since its newest report's code, or None:
    {sha, short, subject, at, why, words, live}. issue: the finding's issue number, when it has one (a commit naming it
    is the surest sign)."""
    rs = reports_of(p)
    if not rs:
        return None
    last = rs[-1]
    line = stems(p.get("line") or "")
    text = "\n".join(str(p.get(f) or "") for f in ("line", "details", "fix"))
    paths = main.named_paths(text)
    best = None
    names_issue = re.compile(rf"(?i)\b(?:part of|fix(?:e[sd])?|close[sd]?|resolve[sd]?)\s+#{int(issue)}(?!\d)") if issue else None
    for c in main.since(last):
        said = line & stems(c["subject"])  # the subject only: a pull request's long body shares words with anything
        why = None
        if names_issue and names_issue.search(c["subject"] + "\n" + c["body"]):
            why, rank = "names its issue", 3
        elif len(said) >= 3 and len(said) * 4 >= len(line):
            why, rank = "names the same problem", 2
        else:
            touched = sorted(paths & set(c["files"]))
            if touched and len(said) >= 2:
                why, rank = f"touched {touched[0]}", 1
        if not why:
            continue
        score = (rank, len(said), c["at"])
        if best is None or score > best[0]:
            best = (score, c, why, sorted(said))
    if not best:
        return None
    _, c, why, words = best
    return {"sha": c["sha"], "short": c["sha"][:8], "subject": fbm.one_line(c["subject"], 120), "at": c["at"], "why": why,
            "words": words[:8], "live": main.contains(c["sha"], main.build),
            "install_since": bool(main.build and last.get("build") and main.build != last.get("build"))}


def held(rows, folder):
    """{key: evidence} for the findings (rows: {key: finding}) that may be fixed already on main. Never raises: a checkout
    git can't read holds nothing back."""
    try:
        main = Main(folder)
    except Exception:  # noqa: BLE001
        return {}
    if not main.refs:
        return {}
    out = {}
    for key, p in rows.items():
        try:
            ev = evidence(p, main, (p.get("receipt") or {}).get("number"))
        except Exception:  # noqa: BLE001  (one odd row never stops the pass)
            ev = None
        if ev:
            out[key] = ev
    return out


def label(ev):
    """"may be fixed already · 0f1cfb7a Fix tests vs task TMPDIR (#427)", for the digest and the person's lists."""
    return f"may be fixed already · {ev['short']} {ev['subject']}"


# ---- the sweep ------------------------------------------------------------------------------

def findings_by_issue(repo, here, copies, there):
    """{issue number: [finding]}: this machine's findings and Triage's copies of other machines', by their receipt or
    their filed link; a copy takes its report times from the other machine's own list (there: {machine: [rows]})."""
    out = {}
    rx = re.compile(rf"github\.com/{re.escape(repo)}/issues/(\d+)", re.I)
    rows_there = {}
    for machine, rows in (there or {}).items():
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict):
                rows_there[f"{machine}:{r.get('id') or r.get('key')}"] = r
    for copy, rows in ((False, here), (True, copies)):
        for key, p in (rows or {}).items():
            if not isinstance(p, dict):
                continue
            rec = p.get("receipt") or {}
            n = rec.get("number") if str(rec.get("repo") or "").lower() == repo.lower() else None
            if not n:
                m = rx.search(" ".join(str(x) for x in (p.get("url"), (p.get("outcome") or {}).get("url")) if x))
                n = int(m.group(1)) if m else None
            if not n:
                continue
            f = {**p}
            if copy:
                r = rows_there.get(key) or {}
                f["reports"] = slim(r.get("reports") or []) or ([{"at": r["at"]}] if r.get("at") else [])
                if not f["reports"]:
                    f.pop("reports", None)
                    f["at"] = None  # posted() rewrote the copy's time: unknown, the issue's own time stands
            out.setdefault(int(n), []).append(f)
    return out


def iso_ms(s):
    """GitHub's UTC time ("2026-11-28T14:54:57Z") in ms, else 0."""
    try:
        return calendar.timegm(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")) * 1000
    except (ValueError, OverflowError):
        return 0


def sweep(folder, repo, issues, here, copies, there=None):
    """The open issues whose every report predates a likely fix on main: [{number, title, url, reports, first, last,
    commit: evidence}], newest fix first. issues: GitHub's open issues ({number, title, body, created_at, html_url}).
    An issue with no local finding counts as reported when it was opened."""
    main = Main(folder)
    if not main.refs:
        return []
    by = findings_by_issue(repo, here, copies, there)
    out = []
    for x in issues:
        n = x.get("number")
        if not isinstance(n, int) or x.get("pull_request"):
            continue
        fs = by.get(n) or []
        if not fs:
            continue  # written by a person, not from reports: nothing to say about when it was seen
        reports = [r for f in fs for r in reports_of(f)]
        if not reports:
            at = iso_ms(x.get("created_at") or x.get("createdAt"))
            reports = [{"at": at}] if at else []
        if not reports:
            continue
        last = max(reports, key=lambda r: r["at"])
        p = {"line": x.get("title") or "", "details": "\n".join(str(f.get("details") or "") for f in fs) or x.get("body") or "",
             "fix": "\n".join(str(f.get("fix") or "") for f in fs), "reports": [last]}
        ev = evidence(p, main, n)
        if ev:
            out.append({"number": n, "title": x.get("title") or "", "url": x.get("html_url") or x.get("url") or "",
                        "reports": len(reports), "first": min(r["at"] for r in reports), "last": last["at"],
                        "on": {k: last[k] for k in ("version", "role") if last.get(k)}, "commit": ev,
                        "from": "its findings"})
    return sorted(out, key=lambda r: (-r["commit"]["at"], r["number"]))
