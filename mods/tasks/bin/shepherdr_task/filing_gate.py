"""The filing gate (dmalis/shepherdr#235, docs/specs/issue-loop.md, "2. File", "The gate"): every path that would post
a finding as a new issue on the person's repo asks here first, so one problem never becomes issue on issue.

On 2026-11-28 Triage filed 182 issues in a day: one problem in other words five to ten times, problems already fixed,
and problems a queued or running task was already fixing. The gate checks, in this order, and the first that holds
decides:

1. **Being fixed now:** a task in the repo's checkout that isn't done (todo, queued, running, ready) and can still start
   (#706: not archived before it started, nor queued behind one that can't start: queue_stall.can_start) covers it: it lists
   the issue the finding is (its number, or the open issue it matches), or its title and the head of its brief say the
   same problem. -> `attach`: nothing new is posted; the report goes to that issue as a comment when the task lists one,
   else to the space's Assistant as news. Once the task is done, a finding with no report after it is held as fixed.
2. **Already open:** an open issue on the same problem: the finding names it, carries its marker (the finding's key), or
   its title says the same. -> `comment`: the new details, with the report's date, go on that issue.
3. **Already fixed:** a commit on main that every report's code lacked (triage_stale.held, #428), or a closed issue or
   merged pull request on the same problem that closed before every report. -> `held`: no post, kept as "may be fixed
   already"; a report made after the fix's install (FRESH_MS after it closed) makes it live again.
4. Only then -> `post`: a new issue.

Each check is deterministic where it can be: issue numbers, the finding's key, the task's listed issues, and the line's
telling words (triage_stale.stems) against a title. A match that is only likely (fewer shared words) never posts:
-> `maybe`, held as "maybe a duplicate of #n". It is settled by one bounded call: the Triage scoring run, an agent that
already runs, reads the held rows with their few candidates (`triage maybe`) and answers one JSON list (`triage
judge`), whose answers code checks against those candidates. The person overrides on the row: their own Yes to the
exact text (its card, or File it… on the Feedback page) posts it as a new issue, whatever the gate said; the backlog's
batch Yes never does.

Each verdict is {go, why, how: rule | words | judge, issue?, task?, commit?, candidates?}, kept on the finding's row
(`gate`) so the Feedback page says which way it went and why.

Reads only: GitHub through the caller's reader (Triage's wrapper, or plain gh for `feedback --file`), the task lists,
and git. Writing the verdict, the comment and the news is the caller's."""

import hashlib
import json
import re
import time

from . import feedback as fbm
from . import triage_stale as stale
from .base import now

GOES = ("post", "attach", "comment", "held", "maybe")
ACTIVE = ("todo", "queued", "running", "ready")   # a task that isn't done: it is being fixed, or will be
STRONG_N, STRONG_F = 4, 0.6     # the same problem in a title: at least 4 telling words shared, 60% of the shorter
MAYBE_N, MAYBE_F = 3, 0.5       # likely the same: 3 shared, half of the shorter (triage_stale's "names the same problem")
MAYBE_DETAILS_N, MAYBE_DETAILS_F = 8, 0.45   # or 2 in the title plus much of what happened
BRIEF_HEAD = 600                # a task's brief, its head only: a long brief shares words with anything
UMBRELLA = 3                    # an issue more than this many open tasks name is an umbrella (Part of #235), never a link
FRESH_MS = 6 * 3600000          # a report this long after its fix closed came from code with the fix (installs follow merges)
CLOSED_DAYS = 90                # the closed issues and merged pull requests read: those changed in the last 90 days
CANDIDATES = 3
NAMED_N = 2        # a #n the report names links it only with this many shared title words; fewer: a candidate
BODY_N, BODY_F = 12, 0.5  # what happened alone, different titles: a candidate                  # a maybe row's candidates, for the judge


# ---- the words ------------------------------------------------------------------------------

def stems(text):
    return stale.stems(text)


def happened(body):
    """An issue body's own words: its What happened, else the body, cut."""
    m = re.search(r"## What happened\n+([\s\S]*?)(?:\n## |$)", str(body or ""))
    return (m.group(1) if m else str(body or ""))[:2000]


def overlap(a, b):
    """(shared telling words, their share of the shorter side's)."""
    sa, sb = (a if isinstance(a, set) else stems(a)), (b if isinstance(b, set) else stems(b))
    if not sa or not sb:
        return 0, 0.0
    n = len(sa & sb)
    return n, n / min(len(sa), len(sb))


def likeness(p, title, body=""):
    """How a finding's words meet an issue's (or a task's): "same" (the same line in words, or a strong title match),
    "maybe", or None; with what decided it."""
    line = p.get("line") or ""
    if fbm.id_of(line) == fbm.id_of(title):
        return "same", "the same words"
    n, f = overlap(line, title)
    if n >= STRONG_N and f >= STRONG_F:
        return "same", f"{n} telling words of its title"
    if n >= MAYBE_N and f >= MAYBE_F:
        return "maybe", f"{n} telling words of its title"
    if n >= 2 and f >= 1.0:  # a short title, every telling word of it shared
        return "maybe", f"all {n} telling words of the shorter title"
    if body:
        mine = "\n".join(str(p.get(k) or "") for k in ("line", "details"))
        n2, f2 = overlap(mine, title + "\n" + happened(body))
        if n >= 2 and n2 >= MAYBE_DETAILS_N and f2 >= MAYBE_DETAILS_F:
            return "maybe", f"{n} words of its title and {n2} of what happened"
        if n2 >= BODY_N and f2 >= BODY_F:  # other words in the title, the same story
            return "maybe", f"{n2} telling words of what happened"
    return None, None


def task_likeness(p, t):
    """A finding against a task: its title and the head of its brief, as a share of the finding's own line."""
    if fbm.id_of(p.get("line") or "") == fbm.id_of(t.get("title") or ""):
        return "same", "the task's own title"
    line = stems(p.get("line") or "")
    head = stems(f"{t.get('title') or ''}\n{str(t.get('prompt') or '')[:BRIEF_HEAD]}")
    if not line or not head:
        return None, None
    n = len(line & head)
    f = n / len(line)
    if n >= STRONG_N and f >= STRONG_F:
        return "same", f"{n} telling words of its title and brief"
    if n >= MAYBE_N and f >= MAYBE_F or n >= 2 and f >= 1.0:
        return "maybe", f"{n} telling words of its title and brief"
    return None, None


def named(text, repo):
    """The issue numbers a text names: #n, owner/name#n of this repo, or its github.com issue links."""
    s = str(text or "")
    out = set()
    if repo:
        r = re.escape(repo)
        out |= {int(n) for n in re.findall(rf"(?i)github\.com/{r}/(?:issues|pull)/(\d+)", s)}
        out |= {int(n) for n in re.findall(rf"(?i)(?<![\w/.-]){r}#(\d+)\b", s)}
    out |= {int(n) for n in re.findall(r"(?<![\w/&#-])#(\d{1,6})\b", s)}
    return {n for n in out if n > 0}


def finding_text(p):
    return "\n".join(str(p.get(k) or "") for k in ("line", "details", "fix"))


def sig(p):
    """What a judgement was for: the finding's words. Changed words ask again."""
    return hashlib.sha1(finding_text(p).encode("utf-8")).hexdigest()[:16]


# ---- what the gate reads --------------------------------------------------------------------

class Facts:
    """What one pass knows: the repo's open issues, its recently closed issues and merged pull requests, and the tasks
    not done in its checkout. A post the pass makes is added (`posted`), so ten copies of one report make one issue."""

    def __init__(self, repo, open_issues=(), closed=(), tasks=(), at=None):
        self.repo = repo
        self.open = {int(x["number"]): x for x in open_issues if isinstance(x, dict) and isinstance(x.get("number"), int)}
        self.closed = [x for x in closed if isinstance(x, dict) and isinstance(x.get("number"), int)]
        self.tasks = list(tasks)
        self.at = at or now()
        self.marks = {}
        self.pending = []   # [(key, finding, verdict)]: rows held for a judgement this pass (`maybe`)
        self.unsettled = []  # [(key, finding)]: creates whose answer was lost, not reconciled yet
        for n, x in self.open.items():
            k = mark_of(x.get("body"))
            if k:
                self.marks.setdefault(k, n)

    def held(self, key, p, v):
        """A row this pass held as `maybe`: a later copy of it joins it instead of posting (ten copies, one question)."""
        if v.get("go") == "maybe":
            self.pending.append((key, p, v))

    def posted(self, number, title, body=""):
        """A new issue this pass made: later rows in the same pass see it as open."""
        if isinstance(number, int) and number > 0:
            self.open[number] = {"number": number, "title": title or "", "body": body or "", "html_url": issue_url(self.repo, number)}
            k = mark_of(body)
            if k:
                self.marks.setdefault(k, number)

    def listed(self):
        """{issue: [tasks that name it]}, umbrellas (named by more than UMBRELLA tasks) left out."""
        out = {}
        for t in self.tasks:
            for n in t.get("issues") or ():
                out.setdefault(n, []).append(t)
        return {n: ts for n, ts in out.items() if len(ts) <= UMBRELLA}


MARK_KEY = re.compile(r"<!-- shepherdr-feedback ([0-9A-Za-z_-]+) rev \d+")


def mark_of(body):
    m = MARK_KEY.search(str(body or ""))
    return m.group(1) if m else None


def issue_url(repo, n):
    return f"https://github.com/{repo}/issues/{n}"


def iso_ms(s):
    return stale.iso_ms(s)


def read_issues(repo, read, at=None):
    """The repo's open issues, and the issues and pull requests closed in the last CLOSED_DAYS (a merged pull request
    counts as a fix, one closed unmerged doesn't), every page, through read(argv) -> (ok, text). -> (open, closed), or
    raises OSError when GitHub couldn't be read (the caller holds everything: never post on doubt)."""
    at = at or now()
    ok, out = read(["api", f"repos/{repo}/issues?state=open&per_page=100", "--paginate"])
    if not ok:
        raise OSError("GitHub couldn't list the repo's open issues")
    opened = [x for x in pages(out) if isinstance(x, dict) and not x.get("pull_request")]
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((at - CLOSED_DAYS * 86400000) / 1000))
    ok, out = read(["api", f"repos/{repo}/issues?state=closed&since={since}&per_page=100", "--paginate"])
    if not ok:
        raise OSError("GitHub couldn't list the repo's closed issues")
    closed = []
    for x in pages(out):
        if not isinstance(x, dict):
            continue
        pr = x.get("pull_request")
        if pr:
            if not (pr or {}).get("merged_at"):
                continue
            closed.append({**x, "_pr": True, "state_reason": "completed", "closed_at": pr.get("merged_at") or x.get("closed_at")})
        else:
            closed.append(x)
    return opened, closed


def pages(text):
    out, i, dec = [], 0, json.JSONDecoder()
    s = str(text or "")
    while True:
        while i < len(s) and s[i].isspace():
            i += 1
        if i >= len(s):
            return out
        try:
            v, i = dec.raw_decode(s, i)
        except ValueError:
            raise OSError("GitHub's answer couldn't be read")
        out.extend(v if isinstance(v, list) else [v])


def tasks_of(lists, repo):
    """The tasks not done in task lists ({folder, prefix, tasks}): [{key, title, prompt, state, done_at, issues}], the
    ones done too (state done) for the done-task hold. issues: what the task names in its title and brief, and the issue
    a Triage fix is linked to."""
    from .triage_fix import linked
    from .queue_stall import can_start
    out = []
    for d in lists:
        if not isinstance(d, dict) or not isinstance(d.get("tasks"), list):
            continue
        pre = d.get("prefix")
        for t in d["tasks"]:
            if not isinstance(t, dict) or not t.get("title"):
                continue
            if t.get("state") in ACTIVE and not can_start(d["tasks"], t):
                # dmalis/shepherdr#706: not started and can't start by itself (archived, after one that can't, its start
                # failed): it fixes nothing now, so it never swallows a report
                continue
            issues = named(f"{t.get('title')}\n{t.get('prompt') or ''}", repo)
            link = linked(t, repo)
            if link:
                issues.add(int(link["issue"]))
            issues |= {n for n in t.get("issues") or () if isinstance(n, int) and n > 0}  # ready --issue (#298)
            out.append({"key": f"{pre}-{t.get('id')}" if pre else f"#{t.get('id')}", "title": fbm.one_line(t["title"], 120),
                        "prompt": str(t.get("prompt") or ""), "state": t.get("state") or "todo",
                        "done_at": int(t.get("done_at") or t.get("ended_at") or 0) or None, "issues": issues})
    return out


def read_tasks(folder, repo):
    """The task lists of the repo's checkout (folder), and of every other folder whose origin is the same GitHub repo,
    read only."""
    from . import store
    from .triage import github_of
    lists = []
    try:
        paths = store.store_files()
    except OSError:
        return []
    for p in paths:
        d = store.read_list(p)
        if not store.is_task_list(d):
            continue
        f = d.get("folder") or ""
        if f == folder or (repo and (github_of(f) or "").lower() == repo.lower()):
            lists.append(d)
    return tasks_of(lists, repo)


# ---- the decision ---------------------------------------------------------------------------

def verdict(go, why, how, **more):
    return {"go": go, "why": why, "how": how, "at": now(), **{k: v for k, v in more.items() if v is not None}}


def issue_ref(x):
    n = int(x["number"])
    return {"number": n, "title": fbm.one_line(x.get("title") or "", 120), "url": x.get("html_url") or "",
            **({"pr": True} if x.get("_pr") else {})}


def task_ref(t):
    return {"key": t["key"], "title": t["title"]}


def last_report(p):
    rs = stale.reports_of(p)
    return rs[-1]["at"] if rs else (p.get("at") or 0)


def decide(p, facts, key=None, fixed=None, judged=None):
    """The gate's verdict for one finding (see the module's words). fixed: triage_stale's evidence for it (a likely fix
    on main), when the caller has it; judged: the scoring run's answer for it ({same_as, why, sig}) when there is one."""
    repo = facts.repo
    text = finding_text(p)
    names = named(text, repo)
    last = last_report(p)
    judged = judged if isinstance(judged, dict) and judged.get("sig") == sig(p) else None
    maybes = []

    # what the judge settled: one of the candidates it was given, or none of them
    pick = (judged or {}).get("same_as")
    if isinstance(pick, str) and pick.startswith("task:"):
        t = next((t for t in facts.tasks if t["key"] == pick[5:] and t["state"] in ACTIVE), None)
        if t:
            return verdict("attach", f"the scoring run judged it the same problem: {judged.get('why') or ''}".strip(),
                           "judge", task=task_ref(t))
    elif isinstance(pick, int) and pick in facts.open:
        return _comment_or_attach(facts, facts.open[pick], f"the scoring run judged it the same problem: {judged.get('why') or ''}".strip(), "judge")
    elif isinstance(pick, int):
        x = next((x for x in facts.closed if x["number"] == pick), None)
        if x and last <= iso_ms(x.get("closed_at")) + FRESH_MS:
            return verdict("held", "the scoring run judged it fixed before: " + (judged.get("why") or ""), "judge", issue=issue_ref(x))

    # the open issue it is, decided by rule first
    own = None  # (issue, why, how)
    k = fpost_key(key)
    if k and k in facts.marks:
        own = (facts.open[facts.marks[k]], "it carries this finding's own key", "rule")
    if not own:
        for n in sorted(names):
            if n not in facts.open:
                continue
            if overlap(p.get("line") or "", facts.open[n].get("title") or "")[0] >= NAMED_N:
                own = (facts.open[n], f"it names #{n}", "rule")
                break
            maybes.append(((0, 0.0), {"issue": issue_ref(facts.open[n]), "why": f"it names #{n}, in passing maybe"}))
    if not own:
        best = None
        for n, x in facts.open.items():
            how, why = likeness(p, x.get("title") or "", x.get("body") or "")
            if how == "same":
                score = overlap(p.get("line") or "", x.get("title") or "")
                if best is None or score > best[0]:
                    best = (score, x, why)
            elif how == "maybe":
                maybes.append((overlap(p.get("line") or "", x.get("title") or ""), {"issue": issue_ref(x), "why": why}))
        if best:
            own = (best[1], best[2], "words")

    # 1. being fixed now
    listed = facts.listed()
    if own and own[0]["number"] in listed:
        t = next((t for t in listed[own[0]["number"]] if t["state"] in ACTIVE), None)
        if t:
            return verdict("attach", f"the task lists #{own[0]['number']} ({own[1]})", own[2], task=task_ref(t), issue=issue_ref(own[0]))
    for n in sorted(names):
        t = next((t for t in listed.get(n, []) if t["state"] in ACTIVE), None)
        if not t:
            continue
        x = facts.open.get(n)
        about = f"{(x or {}).get('title') or ''}\n{t.get('title') or ''}\n{str(t.get('prompt') or '')[:BRIEF_HEAD]}"
        if overlap(p.get("line") or "", about)[0] >= NAMED_N:
            return verdict("attach", f"it names #{n}, which the task lists", "rule", task=task_ref(t),
                           issue=issue_ref(x) if x else None)
        maybes.append(((0, 0.0), {"task": task_ref(t), "why": f"it names #{n}, which the task lists, in passing maybe"}))
    best = None
    for t in facts.tasks:
        if t["state"] not in ACTIVE:
            continue
        how, why = task_likeness(p, t)
        if how == "same":
            mine = sorted(n for n in t["issues"] if n in facts.open and n in listed)  # the one open issue it lists, if one
            return verdict("attach", why, "words", task=task_ref(t),
                           issue=issue_ref(facts.open[mine[0]]) if len(mine) == 1 else None)
        if how == "maybe":
            maybes.append(((0, 0.0), {"task": task_ref(t), "why": why}))
    # 2. already open
    if own:
        return verdict("comment", own[1], own[2], issue=issue_ref(own[0]))

    # 3. already fixed: the task that was fixing it is done, and no report came after it
    covered = (p.get("gate") or {}).get("task") if isinstance(p.get("gate"), dict) else None
    if covered:
        t = next((t for t in facts.tasks if t["key"] == covered.get("key")), None)
        if t and t["state"] == "done" and t.get("done_at") and last <= t["done_at"] + FRESH_MS:
            return verdict("held", "the task that was fixing it is done, and no report came after it", "rule", task=task_ref(t))

    # 3. already fixed: a likely fix on main (#428), or a closed issue or merged pull request before every report
    if fixed:
        return verdict("held", f"a commit on main {fixed.get('why') or 'may fix it'}: {fixed.get('subject') or ''}".strip(), "rule",
                       commit={k: fixed[k] for k in ("short", "subject") if fixed.get(k)})
    best = None
    for x in facts.closed:
        if x.get("state_reason") not in ("completed", "not_planned"):
            continue
        closed_at = iso_ms(x.get("closed_at"))
        if not closed_at or last > closed_at + FRESH_MS:
            continue  # reported again after its fix: it came back, and isn't held by this one
        if x["number"] in names and overlap(p.get("line") or "", x.get("title") or "")[0] >= NAMED_N:
            how, why = "same", f"it names #{x['number']}"
        else:
            how, why = likeness(p, x.get("title") or "", x.get("body") or "")
        if how == "same":
            score = overlap(p.get("line") or "", x.get("title") or "")
            if best is None or score > best[0]:
                best = (score, x, why)
        elif how == "maybe":
            maybes.append((overlap(p.get("line") or "", x.get("title") or ""), {"issue": issue_ref(x), "why": why, "closed": True}))
    if best:
        x = best[1]
        what = "declined before" if x.get("state_reason") == "not_planned" else ("fixed before by a merged pull request" if x.get("_pr") else "fixed before")
        return verdict("held", f"{what}, and every report is older ({best[2]})", "rule" if "names" in best[2] else "words", issue=issue_ref(x))

    # doubt: never posted on it
    shown = set((judged or {}).get("cands") or []) if judged and judged.get("same_as") is None else set()
    maybes.sort(key=lambda m: m[0], reverse=True)
    cands = [m[1] for m in maybes[:CANDIDATES]]
    if cands and not (shown and {ref(c) for c in cands} <= shown):  # a new candidate since the judgement: asked again
        first = cands[0]
        on = f"#{first['issue']['number']}" if first.get("issue") else f"the task “{first['task']['title']}”"
        return verdict("maybe", f"maybe a duplicate of {on} ({first['why']})", "words", candidates=cands)

    # a copy of a row already held for judging: it joins that row, and the one judgement settles both
    if not judged:
        for k2, p2, v2 in facts.pending:
            if k2 != key and likeness(p, p2.get("line") or "")[0]:
                return verdict("maybe", f"the same as another report held for a judgement: “{fbm.one_line(p2.get('line'), 90)}”",
                               "words", candidates=v2.get("candidates"), joins=k2)

    # a create whose answer was lost: the same problem waits until it is reconciled
    for k2, p2 in facts.unsettled:
        if k2 != key and likeness(p, p2.get("line") or "")[0]:
            return verdict("maybe", f"the same as a report whose post isn't confirmed yet: “{fbm.one_line(p2.get('line'), 90)}”",
                           "words", joins=k2)

    # 4. new
    return verdict("post", "the scoring run judged it new" if judged else "nothing open, fixed or being fixed is like it",
                   "judge" if judged else "rule")


def ref(c):
    """A candidate as the judge names it: "#n" for an issue, "task:KEY" for a task."""
    return f"#{c['issue']['number']}" if c.get("issue") else f"task:{(c.get('task') or {}).get('key')}"


def _comment_or_attach(facts, x, why, how):
    listed = facts.listed()
    t = next((t for t in listed.get(x["number"], []) if t["state"] in ACTIVE), None)
    if t:
        return verdict("attach", why, how, task=task_ref(t), issue=issue_ref(x))
    return verdict("comment", why, how, issue=issue_ref(x))


def fpost_key(key):
    """The finding's key as its posts' markers write it."""
    if not key:
        return None
    from .feedback_post import mark_key
    return mark_key(key)


def for_file(p, key, repo):
    """The gate for `feedback --file` (an Assistant drafting for the person, before Triage is on): GitHub read with plain
    gh, the tasks of every checkout of the repo. -> the verdict, or None when GitHub couldn't be read."""
    def read(argv):
        try:
            r = fbm.run([fbm.GH, *argv])
        except OSError:
            return False, ""
        return r.returncode == 0, r.stdout
    try:
        opened, closed = read_issues(repo, read)
    except OSError:
        return None
    return decide(p, Facts(repo, opened, closed, read_tasks(None, repo)), key=key)


# ---- what each verdict posts ----------------------------------------------------------------

def comment_body(p, v, folder=None):
    """The comment a finding adds to its open issue (`comment`, or `attach` with an issue): the report's date and what it
    adds, redacted. The marker comes when the draft is kept."""
    parts = [f"## Reported again\n\n{stale.reported_words(p, folder)}"]
    details = fbm.trim(p.get("details"))
    if details:
        parts.append("## What happened\n\n" + details)
    if p.get("fix"):
        parts.append("## Suggested fix\n\n" + fbm.trim(p["fix"]))
    task = v.get("task")
    tail = f"_Added by Triage: the same problem as this issue ({v.get('why')})" + \
        (f"; a task is already on it" if task else "") + "._"
    parts.append(tail)
    return fbm.redact("\n\n".join(parts))


def comment_target(repo, v):
    """Where a verdict posts: a comment on its issue (`comment`, or `attach` to a task that lists an open issue), else None."""
    x = v.get("issue")
    if v.get("go") == "comment" and x:
        return {"repo": repo, "action": "comment", "issue": int(x["number"])}
    if v.get("go") == "attach" and x and not x.get("pr"):
        return {"repo": repo, "action": "comment", "issue": int(x["number"])}
    return None


# ---- the words the person and the Assistant read --------------------------------------------

def words(v):
    """One line for the Feedback row and the --file answer: which way it went, and why."""
    go = v.get("go")
    i, t = v.get("issue") or {}, v.get("task") or {}
    on = f"“{i.get('title')}” (#{i.get('number')})" if i else ""
    if go == "attach":
        return f"Being fixed now by the task “{t.get('title')}”" + (f", on {on}" if on else "") + f": {v.get('why')}"
    if go == "comment":
        return f"Already open: added to {on}: {v.get('why')}"
    if go == "held":
        if v.get("commit"):
            return f"May be fixed already · {v['commit'].get('short', '')} {v['commit'].get('subject', '')}".rstrip()
        if t and not i:
            return f"May be fixed already by the task “{t.get('title')}”: {v.get('why')}"
        return f"May be fixed already: {on}: {v.get('why')}"
    if go == "maybe":
        return f"Held: {v.get('why')}. Your own Yes posts it as a new issue"
    return f"New: {v.get('why')}"
