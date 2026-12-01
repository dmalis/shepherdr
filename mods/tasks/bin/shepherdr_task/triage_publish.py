"""Triage's publisher (dmalis/shepherdr#235, fork/specs/issue-loop.md, "2. File"): a script, not an agent. The serving
machine's service runs `shepherdr-task triage publish` at most every 10 minutes while something waits. Once Triage is on for
a repo, it is that repo's only publisher.

- **What it posts:** the finding's line as the title, its report's words (goal, what happened, expected), its suggested
  fix and when and on what it was reported (triage_stale.reported_words). Never a log, space, machine, task title or
  key, or anything from settings. A finding that may be fixed already on main waits instead (#428, hold_fixed). Labels:
  `needs-triage` and the kind (`bug` for bug, confusing, workaround and miss; `enhancement` for manual).
- **When it posts by itself:** only when every field of the draft (title, details, fix) came from reports made in the
  repo's space (`sources`, kept per field by feedback.py), and the privacy check passes. A field from another space, or
  whose source isn't known (an older record), makes the draft wait for the app's yes on its exact text (the service's
  `.triage-yes.json`: the Feedback page's Post it today; no command writes it).
- **Posting once:** the friction loop's posting reused (feedback_post.py): the stored draft and its hidden marker,
  `posting`, then `posted`, `refused` or `unsure`, reconciled from the repo's own issues by the marker. A posted create
  leaves a receipt `{repo, number, rev, marker, at}` on its finding and in Triage's record. An unsure post that a whole
  look, made long enough after it, proves isn't there (#409, feedback_post.unsure_post) asks again on its own card; only
  the person's Yes given since posts it, once, right after the pass's own look proves it again (retry).
- **The destination fails closed** (triage.destination): read again with the level, under the record's lock, right
  before each write.
- **One publisher machine:** other machines' findings come in as the service read them (`--there`), copied into
  Triage's record keyed by machine and id; the other machine's own row is never written. A copy always waits for the
  app's yes. One with the same words as a finding here joins it, counted privately.

Every GitHub call goes through triage_gh.call."""

import json
import re

from . import feedback as fbm
from . import feedback_post as fpost
from . import filing_gate as gate
from . import triage as tri
from . import triage_gh as tgh
from . import triage_stale as stale
from .base import Fail, now
from .settings import bare, read_settings

KIND_LABEL = {"bug": "bug", "confusing": "bug", "workaround": "bug", "miss": "bug", "manual": "enhancement"}
DONE_DECISIONS = ("declined", "following")
RETRY_LOOK_MS = 5 * 60000   # a retry goes only this soon after the look that proved its post isn't on GitHub


def kind_label(p):
    return KIND_LABEL.get(p.get("kind") or "bug", "bug")


def compose(p, folder=None):
    """Triage's draft for a finding: {target, title, body, by: "triage", labels}, redacted (the marker comes when kept).
    Its Reported part says when and on what its reports were made (triage_stale.reported_words; folder: the repo's
    checkout, which dates the commits), never this machine's version at posting time."""
    title = fbm.redact(fbm.one_line(p.get("line") or "", fpost.TITLE_MAX))
    parts = []
    details = fbm.trim(p.get("details"))
    parts.append("## What happened\n\n" + (details or "_Not known._"))
    if p.get("fix"):
        parts.append("## Suggested fix\n\n" + fbm.trim(p["fix"]))
    parts.append(f"## Reported\n\n{stale.reported_words(p, folder)}")
    parts.append("_Filed by Triage from a Shepherdr agent's report._")
    return {"title": title, "body": fbm.redact("\n\n".join(parts)), "labels": ["needs-triage", kind_label(p)]}


def fields_of(p):
    """The draft's fields that hold words: the title (line) always, the details and the fix when there are some."""
    return ["line"] + [f for f in ("details", "fix") if p.get(f)]


def own_space(p, space):
    """Every field of the draft came from reports made in the repo's space (its source kept and known)."""
    src = p.get("sources") if isinstance(p.get("sources"), dict) else {}
    if not space or "/" in str(space):
        return False
    return all(src.get(f) and "/" not in str(src[f]) and bare(src[f]) == bare(space) for f in fields_of(p))


def retry(p):
    """A row whose post is in doubt and proved not on GitHub: it waits for the person's own Yes given since that proof
    (triage.since), never posts by itself or in a batch, and goes only right after a look this pass proved it again."""
    return fpost.absent(p.get("post"))


def filed_before(p):
    """The finding already has an issue: a receipt, or an earlier round that was posted, followed or filed."""
    if p.get("receipt"):
        return True
    rounds = p.get("before") if isinstance(p.get("before"), list) else [p.get("before")]
    return any(isinstance(x, dict) and (x.get("url") or (x.get("post") or {}).get("state") in ("posted", "posting", "unsure")
                                        or x.get("state") == "filed") for x in rounds)


def eligible(p):
    """A finding Triage may draft and post (its own state, not GitHub's): not filed, not in doubt, not Never, Follow or Not
    now, its origin's Feedback offers on. A post in doubt that a look proved isn't on GitHub (feedback_post.absent) is
    eligible again, only for the person's own Yes given since (retry, #409)."""
    from .feedback_page import snoozed
    post = p.get("post") or {}
    if p.get("state") in ("filed", "declined") or post.get("state") in ("posted", "posting") \
            or post.get("state") == "unsure" and not fpost.absent(post):
        return False
    if filed_before(p):  # it came back after a fix (feedback_ship.back): its issue exists, never a second create
        return False
    if p.get("decision") in DONE_DECISIONS or snoozed(p):
        return False
    from .feedback_tie import holds
    if holds(p):  # tied to the issue or task that fixes it (#370): not Found, never posted; a report after its fix unties it
        return False
    if p.get("state") == "filing" and now() - (p.get("at") or 0) < fbm.FILING_MS:
        return False
    return bool(p.get("line")) and (p.get("_copy") or fbm.feedback_on(p.get("space")))


def keep_draft(ps, key, new, repo):
    """Stores Triage's draft for one row under the lock (the same text keeps its revision). A draft an Assistant wrote
    for this repo stays as it is (the person may have said yes to it); one for anywhere else is replaced. -> the draft"""
    p = ps[key]
    old = p.get("draft") if isinstance(p.get("draft"), dict) else None
    there = (old or {}).get("target") or {}
    if old and old.get("by") != "triage" and str(there.get("repo") or "").lower() == repo.lower() \
            and (not retry(p) or there.get("action") == "create"):
        return old  # a retry's (#409) only as a new issue, as the gate says now: its comment is replaced, and its card asks again
    want = {"target": {"repo": repo, "action": "create"}, "title": new["title"], "body": new["body"]}
    if old and old.get("by") == "triage" and fpost.same(old, want):
        return old
    dr = fpost.keep_draft(ps, key, want)
    ps[key]["draft"] = {**dr, "by": "triage", "labels": new["labels"]}
    return ps[key]["draft"]


# ---- the rows: this machine's findings, and the copies of other machines' ---------------------

class Copies:
    """Triage's copies of other machines' findings, as one dict under Triage's record's lock (feedback.problems()'s
    shape), so posting reads the same either way."""

    def __enter__(self):
        self._cm = tri.record()
        self._d = self._cm.__enter__()
        return self._d.setdefault("copies", {})

    def __exit__(self, *exc):
        return self._cm.__exit__(*exc)


def rows_lock(copy):
    return Copies() if copy else fbm.problems()


def rows_now(copy):
    """The rows as they are now (a copy, read under their lock)."""
    with rows_lock(copy) as ps:
        return dict(ps)


def copy_in(path):
    """Other machines' findings as the service read them ({machine: [rows]} in a file): each one not filed or decided
    there is copied in, keyed "<machine>:<id>"; its fields only, never the other machine's row. One with the same words
    as a finding here joins it (counted privately). -> how many copies changed"""
    try:
        with open(path) as f:
            there = json.load(f)
    except (OSError, ValueError):
        return 0
    if not isinstance(there, dict):
        return 0
    here = fbm.problems_read()
    ids_here = {fbm.id_of(p.get("line") or "") for p in here.values() if p.get("line")}
    changed = 0
    with Copies() as cs:
        for machine, rows in there.items():
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", str(machine)) or not isinstance(rows, list):
                continue
            for r in rows:
                if not isinstance(r, dict) or not r.get("line"):
                    continue
                key = f"{machine}:{r.get('id') or r.get('key')}"
                post = r.get("post") or {}
                gone = r.get("state") in ("filed", "declined") or post.get("state") in ("posted", "posting", "unsure") \
                    or r.get("decision") in DONE_DECISIONS \
                    or (r.get("fixed_by") or {}).get("state") in ("fixing", "open", "done")  # tied there (#370)
                c = cs.get(key) or {}
                if gone and not c:
                    continue
                joined = fbm.id_of(r["line"]) in ids_here
                # when and on what each report was made (#428): the other machine's times, never its spaces or words
                reports = stale.slim(r.get("reports") or []) or ([{"at": r["at"]}] if r.get("at") else [])
                fields = {"id": key, "machine": machine, "line": fbm.one_line(r["line"]), "details": r.get("details"),
                          "fix": r.get("fix"), "kind": r.get("kind"), "space": f"{machine}/{r.get('space') or ''}",
                          "count": r.get("count") or len(r.get("reports") or []) or 1, "_copy": True,
                          **({"reports": reports} if reports else {}),
                          **({"joined": True} if joined else {}), **({"there_done": True} if gone else {})}
                new = {**c, **fields}
                if not gone:  # dmalis/shepherdr#370: as it is there now (untied there, it is Found again), the hub's own record kept
                    new.pop("there_done", None)
                if new != c:
                    cs[key] = new
                    changed += 1
    return changed


# ---- posting once ---------------------------------------------------------------------------

def post_args(dr):
    t = dr["target"]
    if t["action"] == "comment":
        return ["issue", "comment", str(t["issue"]), "--repo", t["repo"]]
    argv = ["issue", "create", "--repo", t["repo"], "--title", dr["title"]]
    for lab in dr.get("labels") or ["needs-triage", "bug"]:
        argv += ["--label", lab]
    return argv


def post_one(key, copy, pub, ctx):
    """Posts one row's stored draft once. -> "posted", "refused", "unsure", "waits" (didn't go out: no yes for this very
    text, the check or GitHub's limit), "pace" or "bulk-pace" (Triage's own cap, or the batch's ceiling, is full: it
    waits, and the other kind still goes) or "stop" (the level, the destination, the pause or GitHub's limit: nothing more this
    pass). Whether it may go (the app's yes for this exact draft, or every field from the repo's space and the
    privacy check) is decided under the same lock that reserves the post: a draft replaced meanwhile is judged as it is."""
    with rows_lock(copy) as ps:
        p = ps.get(key)
        d = read_settings()
        if tri.publisher(d) != pub:  # the level, destination and pause, read again under the record's lock
            return "stop"
        # a copy whose finding was decided on its own machine (declined, filed there) since its yes never posts here
        if not isinstance(p, dict) or not eligible(p) or p.get("there_done") or p.get("joined") or not isinstance(p.get("draft"), dict):
            return "waits"
        dr = p["draft"]
        if str(dr["target"].get("repo") or "").lower() != pub["repo"].lower():
            return "waits"
        yes = tri.yes_for(key, p, pub["repo"])
        prev = p.get("post") if retry(p) else None
        # a post proved not on GitHub goes again only on the person's own Yes since that proof (triage.since), right
        # after a look proved it again: never by itself, never from a batch
        if prev and (not yes or now() - int(prev.get("looked") or 0) > RETRY_LOOK_MS
                     or tri.yes_from(key, p, pub["repo"]) == "batch"):
            return "waits"
        # the person's No to this very text keeps it private: it never posts by itself either
        if not yes and (tri.yes_for(key, p, pub["repo"], "no") or not auto_ok(p, dr, pub, ctx)):
            return "waits"
        dr = {**dr, "body": fpost.fresh(key, dr["body"])}  # a draft from before mark_key: its marker names no machine
        # a yes from the backlog's batch card: never past the privacy check (the batch holds only drafts that pass it;
        # one that fails now waits for its own card), and paced by GitHub's limits instead of Triage's cap. A held
        # draft's own Yes in the backlog's review goes with the batch too, at its pace: its own Yes, so past the check
        src = tri.yes_from(key, p, pub["repo"]) if yes and dr["target"]["action"] == "create" else None
        batch = src == "batch"
        bulk = src in ("batch", "backlog")
        if batch:
            # the privacy inputs read again for each batch post (a word added to the deny list during the pass counts),
            # used for this check and for the wrapper's own check of the text right before gh
            ctx = tri.ctx_for(pub["folder"], pub["repo"])
            if privacy(p, dr, lambda t: _check(t, ctx)):
                return "waits"
        post = {"state": "posting", "rev": dr["rev"], "target": dr["target"], "started": now(),
                "mark": fpost.mark_of(dr["body"]) or fpost.marker(key, dr["rev"]), "by": "triage",
                **({"retry_of": {k: prev[k] for k in ("started", "err", "why", "absent_at") if prev.get(k)}} if prev else {})}
        ps[key] = {**p, "draft": dr, "post": post}
    argv = post_args(dr)
    text = (dr["title"] + "\n" if dr["target"]["action"] == "create" else "") + fpost.shown(dr["body"])
    try:
        res = tgh.call(argv, repo=pub["repo"], text=text, body=dr["body"], write=True,
                       create=dr["target"]["action"] == "create", yes=yes and not batch, ctx=ctx,
                       still=lambda: tri.publisher() == pub, bulk=bulk)
    except Exception as e:  # noqa: BLE001  (anything else: nobody knows whether it went out)
        res = tgh.Result(False, err=f"{type(e).__name__}: {e}", sent=True, why="failed")
    if not res.sent:
        with rows_lock(copy) as ps:
            p = ps.get(key) or {}
            if (p.get("post") or {}).get("started") == post["started"]:
                # nothing went out: the row as it was (a retry's post in doubt stays, its yes still counts)
                ps[key] = {**p, "post": prev} if prev else {k: v for k, v in p.items() if k != "post"}
        # a cap full (Triage's own, or the batch's ceiling): this one waits, and the other kind still goes this pass
        if res.why == "pace":
            return "bulk-pace" if bulk else "pace"
        return "waits" if res.why in ("private", "hit", "unsure") else "stop"
    urls = re.findall(r"https://github\.com/\S+", res.out or "")
    if res.ok and urls:
        posted(key, copy, post, urls[-1])
        return "posted"
    said = fbm.one_line(res.err or res.out or "gh gave no answer", 300)
    state = "refused" if not urls and fpost.REFUSED.search(said) else "unsure"
    with rows_lock(copy) as ps:
        p = ps.get(key) or {}
        if (p.get("post") or {}).get("started") == post["started"]:
            # gh's own error is kept (`err`): a later look's note goes in `why` beside it (feedback_post.unsure_post)
            ps[key] = {**p, "post": {**post, "state": state, "why": said, **({"err": said} if state == "unsure" else {})}}
    return state


def number_of(url):
    m = re.search(r"/issues/(\d+)", url or "")
    return int(m.group(1)) if m else None


def posted(key, copy, post, url):
    """The post went out: filed, with its receipt (a create), on the finding and in Triage's record."""
    t = post["target"]
    issue = re.sub(r"[#?].*$", "", url if t["action"] == "create" else f"https://github.com/{t['repo']}/issues/{t['issue']}")
    n = number_of(issue)
    receipt = {"repo": t["repo"], "number": n, "rev": post["rev"], "marker": post["mark"], "at": now()}
    with rows_lock(copy) as ps:
        p = ps.get(key) or {}
        if (p.get("post") or {}).get("started") != post.get("started"):
            return
        ps[key] = {**{k: v for k, v in p.items() if k not in ("approval", "back")}, "state": "filed", "at": now(),
                   "url": url, "post": {**post, "state": "posted", "url": url}, "outcome": {"url": issue},
                   **({"receipt": receipt} if t["action"] == "create" and n else {})}
    if t["action"] == "create" and n:
        with tri.record() as d:
            tri.repo_rec(d, t["repo"]).setdefault("receipts", {})[str(n)] = {**receipt, "key": key}


def reconcile(key, copy, repo, ctx):
    """A post whose answer was lost, looked for by its marker on GitHub (the repo's issues by any author since it began, or the
    issue's comments), every page, through the wrapper. -> "posted" or "unsure" (never posted again)"""
    with rows_lock(copy) as ps:
        p = ps.get(key) or {}
    post = p.get("post") or {}
    if post.get("state") == "posted":
        return "posted"
    if post.get("state") not in ("posting", "unsure") or post.get("state") == "posting" and not fpost.stale(post):
        return "skip"
    t, mark = post["target"], post.get("mark") or fpost.marker(key, post["rev"])
    since = fpost.iso((post.get("started") or 0) - fpost.SINCE_SLACK_MS)
    read_at = now()
    if t["action"] == "comment":
        r = tgh.read(["api", f"repos/{t['repo']}/issues/{t['issue']}/comments?since={since}&per_page=100", "--paginate"], repo=repo, ctx=ctx)
    else:  # every author's issues, not only the signed-in one's: gh may be signed in as someone else since (#409)
        r = tgh.read(["api", f"repos/{t['repo']}/issues?state=all&since={since}&per_page=100", "--paginate"], repo=repo, ctx=ctx)
    if not r.ok:
        return still_unsure(key, copy, post, fbm.one_line(r.err or r.why or "gh failed", 200))
    try:
        items = tgh.pages(r.out)
    except ValueError:
        return still_unsure(key, copy, post, "GitHub's answer couldn't be read")
    hit = next((x for x in items if isinstance(x, dict) and fpost.same_mark(fpost.mark_of(x.get("body")), mark, key) and x.get("html_url")), None)
    if hit:
        posted(key, copy, post, str(hit["html_url"]))
        return "posted"
    return still_unsure(key, copy, post, "not found on GitHub", read_at)


def still_unsure(key, copy, post, why, read_at=None):
    """Still unsure after a look, gh's own error kept (feedback_post.unsure_post). read_at: when a whole read that
    found no marker began; one SETTLE_MS or more after the attempt proves it isn't on GitHub (retry)."""
    with rows_lock(copy) as ps:
        p = ps.get(key) or {}
        cur = p.get("post") or {}
        if cur.get("started") == post.get("started") and cur.get("state") in ("posting", "unsure"):
            ps[key] = {**p, "post": fpost.unsure_post(cur, why, read_at)}
    return "unsure"


def reconcile_all(repo, folder):
    """Turn-on step 3: every post in flight to this repo (posting or unsure, Triage's or the old posting's), reconciled
    by its marker. -> {"posted": n, "unsure": n}"""
    out = {"posted": 0, "unsure": 0}
    rows = [(k, False) for k, p in fbm.problems_read().items()
            if str(((p.get("post") or {}).get("target") or {}).get("repo") or "").lower() == repo.lower()
            and (p.get("post") or {}).get("state") in ("posting", "unsure")]
    if not rows:
        return out
    ctx = tri.ctx_for(folder, repo)
    for key, copy in rows:
        r = reconcile(key, copy, repo, ctx)
        if r in out:
            out[r] += 1
    return out


# ---- may be fixed already (#428) ------------------------------------------------------------

def hold_fixed(pub, ctx=None):
    """The findings waiting to be filed whose every report came from code without a likely fix on the repo's main
    (triage_stale.held): {key: evidence}. A local finding counts the reports of other machines' copies it joined. Kept
    in Triage's record (`maybe_fixed`, for the cards and the digest), whole each pass, so one reported again from code
    that has the fix is live again at once. Its line is kept only when it passes the privacy check (the digest shows
    it in the space's chat)."""
    from . import triage_public as public
    rows, joined = {}, {}
    copies = tri.record_read().get("copies") or {}
    for key, p in copies.items():
        if isinstance(p, dict) and p.get("joined") and p.get("line"):
            joined.setdefault(fbm.id_of(p["line"]), []).extend(stale.reports_of(p))
    for copy, ps in ((False, fbm.problems_read()), (True, copies)):
        for key, p in ps.items():
            if isinstance(p, dict) and eligible(p) and not p.get("joined") and not p.get("there_done"):
                more = [] if copy else joined.get(fbm.id_of(p.get("line") or ""), [])
                rows[key] = {**p, "reports": stale.reports_of(p) + more} if more else p
    fixed = stale.held(rows, pub["folder"]) if rows else {}
    ctx = ctx or {}

    def shown(line):
        line = fbm.one_line(line, 120)
        ok = public.check(line, ctx.get("deny"), ctx.get("known"), ctx.get("redact"))["verdict"] == "pass"
        return {"line": line} if ok else {}
    keep = {k: {**{x: ev[x] for x in ("short", "subject", "why", "at", "live")}, **shown(rows[k].get("line"))}
            for k, ev in fixed.items()}
    with tri.record() as d:
        r = tri.repo_rec(d, pub["repo"])
        if keep:
            r["maybe_fixed"] = keep
        else:
            r.pop("maybe_fixed", None)
    return fixed


def maybe_fixed(repo):
    """What the last pass held back as may be fixed already: {key: {short, subject, why, at, live, line}}."""
    try:
        return ((tri.record_read().get("repos") or {}).get(repo.lower()) or {}).get("maybe_fixed") or {}
    except tri.Unreadable:
        return {}


# ---- the pass -------------------------------------------------------------------------------

def _check(text, ctx):
    from . import triage_public as public
    return public.check(text, ctx.get("deny"), ctx.get("known"), ctx.get("redact"))


def privacy(p, dr, check):
    """What the privacy check found in a draft and in the finding's own words before redaction (what redaction changed
    was private: the person decides): [] when both pass, else the kinds with their line, never the text."""
    raw = "\n".join(str(p.get(f) or "") for f in ("line", "details", "fix"))
    found = []
    for text in (dr["title"] + "\n" + fpost.shown(dr["body"]), raw):
        c = check(text)
        if c["verdict"] != "pass":
            found += [f"{x['kind']}, line {x['line']}" for x in c.get("found") or []] or [c["verdict"]]
    return list(dict.fromkeys(found))[:6]


def auto_ok(p, dr, pub, ctx):
    """It posts by itself: Triage's own draft, every field from the repo's space, and the privacy check passes, on the
    draft and on the finding's own words."""
    if dr.get("by") != "triage" or p.get("_copy") or not own_space(p, pub["space"]):
        return False
    return not privacy(p, dr, lambda t: _check(t, ctx))


def held_why(p, dr, copy, pub, check):
    """Why a draft waits for the app's yes, as the card says it: {why: machine | written | unknown | space | private,
    found?: [the kinds the privacy check found, with their line, never the text]}. check(text) -> the check's answer."""
    if copy or p.get("_copy"):
        return {"why": "machine"}
    if dr.get("by") != "triage":
        return {"why": "written"}
    src = p.get("sources") if isinstance(p.get("sources"), dict) else {}
    if not pub or not own_space(p, pub["space"]):
        return {"why": "unknown" if any(not src.get(f) for f in fields_of(p)) else "space"}
    return {"why": "private", "found": privacy(p, dr, check)}


def waiting_rows():
    """Findings with a Triage draft that wait for the person's yes in the app: [{key, copy, rev, hash, title, body,
    target, at, why, found?, err?, kind, label, batch}] (the service's cards read this, and the digest counts it). One the
    person said No to, for its exact text, no longer waits: it stays private until its text changes. One whose post went
    missing (a look proved it isn't on GitHub) asks on its own card, `why: "retry"` with gh's own error (`err`).

    `batch`: the draft may go in the backlog's one batch yes (a new issue whose words and the finding's own pass the
    privacy check); one that doesn't keeps its own card, with what the check found (`found`)."""
    from . import triage_public as public
    pub = tri.publisher()
    out = []
    ctx = []  # read once, only when an own-space draft needs its check

    def context():
        if not ctx:
            ctx.append(tri.ctx_for(pub["folder"], pub["repo"]))
        return ctx[0]

    def posts_by_itself(p, dr):
        return auto_ok(p, dr, pub, context())

    def check(text):
        c = context()
        return public.check(text, c.get("deny"), c.get("known"), c.get("redact"))
    fixed = maybe_fixed(pub["repo"]) if pub else {}
    for copy, rows in ((False, fbm.problems_read()), (True, (tri.record_read().get("copies") or {}))):
        for key, p in rows.items():
            if not isinstance(p, dict) or not eligible(p) or p.get("joined") or p.get("there_done"):
                continue  # a copy whose finding is done on its own machine asks nothing any more
            if key in fixed:
                continue  # may be fixed already (#428): no card; reported again from code with the fix, it asks again
            if pub and not quiet_ok(p):
                continue  # the filing gate holds it (being fixed, covered, fixed before, maybe a duplicate) or hasn't
                # seen it yet: no card. The Feedback page says why, and its File it… is the person's own Yes
            dr = p.get("draft") if isinstance(p.get("draft"), dict) else None
            if not dr or (pub and str(dr["target"].get("repo") or "").lower() != pub["repo"].lower()):
                continue
            if pub and tri.yes_for(key, p, pub["repo"], "no"):
                continue  # No to this very text keeps it private
            # Yes to this very text waits only for the publisher's pace; a batch's yes never goes past the privacy
            # check, so one that fails it now (a new word on the deny list) asks again on its own card
            if pub and tri.yes_for(key, p, pub["repo"]) and not (
                    tri.yes_for(key, p, pub["repo"], batch=True) and privacy(p, dr, check)):
                continue
            again = retry(p)  # its post went missing (#409): it asks on its own card, whatever posted it before
            if not again and dr.get("by") == "triage" and not copy and pub and own_space(p, pub["space"]) and posts_by_itself(p, dr):
                continue  # posts by itself: not waiting (one its privacy check holds back waits for the yes)
            body = fpost.shown(dr["body"])
            if again:
                err = fbm.one_line(p["post"].get("err") or "", 200)
                held = {"why": "retry", **({"err": err} if err else {})}
            else:
                held = held_why(p, dr, copy, pub, check)
            found = held.get("found") if held["why"] == "private" else (privacy(p, dr, check) if pub else ["unsure"])
            at = tri.retry_at(p) if again else 0  # a retry's Yes is bound to its proof too (tri.card_hash)
            out.append({"key": key, "copy": copy, "rev": dr["rev"], "title": dr["title"], "body": body,
                        "target": dr["target"], "hash": tri.card_hash(tri.yes_hash(dr["target"], dr["title"], body), at),
                        **({"retry_at": at} if at else {}), "at": int(dr.get("at") or p.get("at") or 0), **held,
                        **({"found": found} if found else {}), "kind": p.get("kind") or None, "label": kind_label(p),
                        "batch": not again and not found and dr["target"].get("action") == "create"})
    return out


# ---- the filing gate (filing_gate.py): before each post, being fixed, open, fixed before, new -----------------------

COMMENT_GAP_MS = 24 * 3600000   # one Triage comment per issue a day: more copies of it are covered by that comment
HOLDS = ("held", "maybe")


def quiet_ok(p):
    """The row's last verdict lets its draft ask for a yes: a new issue, or a comment it would post. A row the gate
    hasn't seen yet asks as before: its post still goes through the gate first, whatever the yes."""
    v = p.get("gate") if isinstance(p.get("gate"), dict) else None
    if not v:
        return True
    if v.get("quiet"):
        return False
    to = gate.comment_target("-", v)
    return v.get("go") == "post" or bool(to)


def gate_facts(pub, ctx):
    """The pass's facts for the gate: the repo's open and recently closed issues and merged pull requests, through the
    wrapper (every page), and the tasks not done in its checkout. None when GitHub couldn't be read: nothing new is
    posted on doubt."""
    def read(argv):
        r = tgh.read(argv, repo=pub["repo"], ctx=ctx)
        return r.ok, r.out
    try:
        opened, closed = gate.read_issues(pub["repo"], read)
    except OSError:
        return None
    return gate.Facts(pub["repo"], opened, closed, gate.read_tasks(pub["folder"], pub["repo"]))


def judged_of(repo):
    """The scoring run's answers for held rows (triage judge): {key: {same_as, why, sig, at}}."""
    try:
        return ((tri.record_read().get("repos") or {}).get(repo.lower()) or {}).get("judged") or {}
    except tri.Unreadable:
        return {}


def gate_draft(ps, key, v, pub):
    """The draft a verdict posts, kept under the row's lock: a comment on its issue (already open, or the open issue the
    task fixing it lists), else the new issue's. The same text keeps its revision, so a yes for it still counts."""
    p = ps[key]
    to = gate.comment_target(pub["repo"], v) if v else None
    if not to:
        return keep_draft(ps, key, compose(p, pub["folder"]), pub["repo"])
    old = p.get("draft") if isinstance(p.get("draft"), dict) else None
    there = (old or {}).get("target") or {}
    if old and old.get("by") != "triage" and str(there.get("repo") or "").lower() == pub["repo"].lower() \
            and (not retry(p) or (there.get("action") == "comment" and str(there.get("issue")) == str(to.get("issue")))):
        return old  # an Assistant's draft for this repo stays (the person may have said yes to it); a retry's (#409)
        # only when it already goes where the gate says: else the gate's comment replaces it, and its card asks again
    want = {"target": to, "title": "", "body": gate.comment_body(p, v, pub["folder"])}
    if old and old.get("by") == "triage" and fpost.same(old, want):
        return old
    dr = fpost.keep_draft(ps, key, want)
    ps[key]["draft"] = {**dr, "by": "triage", "labels": []}
    return ps[key]["draft"]


def commented(repo):
    try:
        return ((tri.record_read().get("repos") or {}).get(repo.lower()) or {}).get("commented") or {}
    except tri.Unreadable:
        return {}


def gate_one(key, copy, pub, facts, judged, recent, fixed=None):
    """The gate for one row, right before its post (so a post earlier in the pass counts). Writes the verdict on the
    row (`gate`) and the draft it posts. -> "post" (its draft goes: a new issue, or a comment on the issue it is),
    "covered" (an issue already got this problem's report today, or the space's Assistant was told about the task on
    it), "held", "maybe" or "waits" (not eligible now, or GitHub couldn't be read)."""
    repo = pub["repo"]
    tell = None
    with rows_lock(copy) as ps:
        p = ps.get(key)
        if not isinstance(p, dict) or not eligible(p) or p.get("joined") or p.get("there_done"):
            return "waits"
        dr = p.get("draft") if isinstance(p.get("draft"), dict) else {}
        # the person's own Yes to this very new-issue text, given after the row said why it isn't filed (File it… and
        # Post it, or its own card), posts it whatever the gate says; a yes from before that, or the backlog's batch
        # Yes, never does
        shown = int(p.get("gate_shown") or 0)
        # a retry's Yes (#409) answered "post it again", not the gate's why: the gate decides again
        if not retry(p) and (dr.get("target") or {}).get("action") == "create" and shown and tri.yes_from(key, p, repo) in ("card", "backlog") \
                and tri.yes_at(key, p, repo) > shown:
            ps[key] = {**p, "gate": gate.verdict("post", "your own Yes for this text", "person")}
            return "post"
        if facts is None:
            return "waits"
        v = gate.decide(p, facts, key=key, fixed=fixed, judged=judged.get(key))
        to = gate.comment_target(repo, v)
        if to:
            last = recent.get(str(to["issue"]))
            if last and last.get("key") != key and now() - int(last.get("at") or 0) < COMMENT_GAP_MS:
                v = {**v, "quiet": True}  # this problem's report went on that issue today: covered, not said again
        elif v["go"] == "attach" and (p.get("gate") or {}).get("told") != (v.get("task") or {}).get("key"):
            tell = v  # told once it is sent (below): a space with no Assistant now is told on a later pass
        if (p.get("gate") or {}).get("told") and v["go"] == "attach":
            v = {**v, "told": p["gate"]["told"]}
        ps[key] = {**p, "gate": v, **({"gate_shown": int(p.get("gate_shown") or now())} if v["go"] != "post" else {})}
        facts.held(key, p, v)
        if v["go"] in ("post", "comment", "attach") and not v.get("quiet") and (v["go"] == "post" or to):
            gate_draft(ps, key, v, pub)
            go = "post"
        else:
            go = "covered" if v["go"] in ("comment", "attach") else "fixed" if v["go"] == "held" and v.get("commit") else v["go"]
        line = p.get("line") or ""
    if tell:
        task = tell.get("task") or {}
        if tri.tell(pub["space"], f"A new report of a problem the task “{task.get('title')}” is already fixing, not filed: "
                                  f"“{fbm.one_line(line, 160)}”. If it adds something that task needs, pass it on."):
            with rows_lock(copy) as ps:
                p = ps.get(key)
                if isinstance(p, dict) and (p.get("gate") or {}).get("go") == "attach":
                    ps[key] = {**p, "gate": {**p["gate"], "told": task.get("key")}}
    return go


ref_of = gate.ref


def maybe_rows(repo):
    """The rows the gate holds as maybe a duplicate, waiting for one judgement (`triage maybe`), oldest first: [{key,
    line, details, fix, candidates: [{ref, title, why, closed?}]}]. A row the scoring run already judged on these very
    words isn't listed; one that joins another held row is settled with it."""
    judged = judged_of(repo)
    out = []
    copies = tri.record_read().get("copies") or {}
    for ps in (fbm.problems_read(), copies):
        for key, p in ps.items():
            v = p.get("gate") if isinstance(p, dict) else None
            if not isinstance(v, dict) or v.get("go") != "maybe" or not eligible(p) or p.get("joined"):
                continue
            j = judged.get(key) or {}
            if j.get("sig") == gate.sig(p) and {ref_of(c) for c in v.get("candidates") or []} <= set(j.get("cands") or []):
                continue  # judged on these very words and candidates
            cands = [{"ref": ref_of(c), "title": (c.get("issue") or c.get("task") or {}).get("title") or "", "why": c.get("why") or "",
                      **({"closed": True} if c.get("closed") else {})} for c in v.get("candidates") or []]
            out.append({"key": key, "at": int(p.get("at") or 0), "line": fbm.one_line(p.get("line") or "", 200),
                        "details": fbm.trim(p.get("details"))[:1200] if p.get("details") else "",
                        "fix": fbm.one_line(p.get("fix") or "", 300), "candidates": cands, **({"joins": v["joins"]} if v.get("joins") else {})})
    return sorted(out, key=lambda r: r["at"])


def judge(repo, answers):
    """The scoring run's answers for held rows (`triage judge`): [{key, same_as: "#n" | "task:KEY" | null, why}]. Each is
    checked: its row is held as maybe now, and same_as is one of the candidates it was given (or null: a new problem).
    A row that joins another takes that row's answer too. Kept in Triage's record (`judged`) with the row's words, so
    changed words ask again; the next publisher pass acts on it. -> {applied: [keys], refused: [{key, why}]}"""
    if not isinstance(answers, list):
        raise Fail("triage judge takes one JSON list: [{key, same_as, why}].")
    rows = {r["key"]: r for r in maybe_rows(repo)}
    every = {**(tri.record_read().get("copies") or {}), **fbm.problems_read()}
    applied, refused, keep = [], [], {}
    for a in answers:
        key = a.get("key") if isinstance(a, dict) else None
        r = rows.get(key)
        if not r:
            refused.append({"key": key, "why": "not a row held as maybe a duplicate now (triage maybe lists them)"})
            continue
        same = a.get("same_as")
        refs = [c["ref"] for c in r["candidates"]]
        if same is not None and same not in refs:
            refused.append({"key": key, "why": f"same_as must be one of {', '.join(refs) or 'its candidates'}, or null"})
            continue
        why = fbm.one_line(str(a.get("why") or ""), 200)
        if not why:
            refused.append({"key": key, "why": "why: one plain line"})
            continue
        val = int(same[1:]) if isinstance(same, str) and same.startswith("#") else same
        for k in [key] + [k2 for k2, r2 in rows.items() if r2.get("joins") == key]:
            if k in every:
                keep[k] = {"same_as": val, "why": why, "sig": gate.sig(every[k]), "cands": refs, "at": now()}
        applied.append(key)
    if keep:
        with tri.record() as d:
            r = tri.repo_rec(d, repo)
            r["judged"] = {**{k: v for k, v in (r.get("judged") or {}).items() if k in every}, **keep}
    return {"applied": applied, "refused": refused}


def gate_check(folder, repo, title, details="", fix=""):
    """`triage gate`, read only: the gate's verdict for a problem about to be filed by hand (a skill's `gh issue
    create`), with its words for the person."""
    facts = gate_facts({"repo": repo, "folder": folder}, tri.ctx_for(folder, repo))
    if facts is None:
        raise Fail("GitHub couldn't be read to check for duplicates: file nothing yet, try again.")
    p = {"line": title, "details": details, "fix": fix, "at": now(), "reports": [{"at": now()}]}
    v = gate.decide(p, facts)
    return {**v, "words": gate.words(v)}


def after_post(key, copy, pub, facts, recent):
    """A post went out: a new issue is open for the rest of the pass; a comment covers its issue for a day."""
    with rows_lock(copy) as ps:
        p = ps.get(key) or {}
    t = (p.get("post") or {}).get("target") or {}
    if facts is None:  # the person's own yes went out while GitHub couldn't be read: the next pass reads it
        return
    if t.get("action") == "create" and (p.get("receipt") or {}).get("number"):
        dr = p.get("draft") or {}
        facts.posted(int(p["receipt"]["number"]), dr.get("title") or p.get("line") or "", dr.get("body") or "")
    elif t.get("action") == "comment" and t.get("issue"):
        recent[str(t["issue"])] = {"key": key, "at": now()}
        with tri.record() as d:
            r = tri.repo_rec(d, pub["repo"])
            keep = {n: x for n, x in (r.get("commented") or {}).items() if now() - int(x.get("at") or 0) < COMMENT_GAP_MS}
            r["commented"] = {**keep, str(t["issue"]): {"key": key, "at": now()}}


def publish(there=None, for_s=None):
    """One publisher pass: other machines' findings copied in, then each waiting finding drafted and, when it may be,
    posted once, at the pace. for_s: the pass's time (seconds): once it is up, nothing more starts and `more` says the
    rest waits for the next pass (the service runs it soon), so a batch of a hundred never outlives its caller.
    -> {posted, waits, unsure, refused, why?, more?}"""
    out = {"posted": 0, "waits": 0, "unsure": 0, "refused": 0}
    until = now() + int(for_s * 1000) if for_s else None
    pub = tri.publisher()
    if not pub:
        return {**out, "why": "Triage files no repo's findings here now (off, paused, not this repo, or no destination)."}
    if there:
        out["copied"] = copy_in(there)
    ctx = tri.ctx_for(pub["folder"], pub["repo"])
    fixed = hold_fixed(pub, ctx)
    facts, judged, recent, unsettled = False, judged_of(pub["repo"]), dict(commented(pub["repo"])), []
    for copy in (False, True):
        with rows_lock(copy) as ps:
            todo = []
            for key, p in ps.items():
                if not isinstance(p, dict):
                    continue
                if (p.get("post") or {}).get("state") in ("unsure",) or fpost.stale(p.get("post") or {}):
                    todo.append((key, "reconcile"))
                    continue
                if not eligible(p) or p.get("joined") or p.get("there_done"):  # decided on its own machine: no draft, no post
                    continue
                # the draft its last verdict posts (a comment on its issue, or a new issue): the gate decides again below
                gate_draft(ps, key, p.get("gate") if isinstance(p.get("gate"), dict) else None, pub)
                todo.append((key, "post"))  # may be fixed already (#428): the gate weighs it, after a task or open issue
        todo.sort(key=lambda x: x[1] != "reconcile")  # lost answers first: a paraphrase of one waits for it
        for key, what in todo:
            if until and now() >= until:
                out["more"] = True
                return out
            if what == "reconcile":
                r = reconcile(key, copy, pub["repo"], ctx)
                row = rows_now(copy).get(key) or {}
                if r == "unsure" and retry(row) and tri.yes_for(key, row, pub["repo"]):
                    # not on GitHub, proved by this very look, and the person's own Yes since that proof: the filing
                    # gate first, as for any post (an issue for it filed meanwhile makes it a comment, a changed text
                    # a new draft: either asks again on its card), then posted once
                    if facts is False:
                        facts = gate_facts(pub, ctx)
                        if facts is not None:
                            facts.unsettled = unsettled
                    g = gate_one(key, copy, pub, facts, judged, recent, fixed.get(key)) if facts is not None else "waits"
                    if g != "post":
                        out[g] = out.get(g, 0) + 1
                        unsettled.append((key, rows_now(copy).get(key) or {}))
                        continue
                    r = post_one(key, copy, pub, ctx)
                    if r == "posted":
                        after_post(key, copy, pub, facts or None, recent)
                    elif r == "stop":
                        out["why"] = "Stopped: the level, the destination, the pause or GitHub's limit changed."
                        return out
                    elif r == "pace":
                        out.setdefault("why", "Triage's pace: at most 10 new issues an hour and 30 a day per repo; the rest wait.")
                    out[r if r in out else "waits"] += 1
                    if r not in ("posted", "refused"):
                        unsettled.append((key, rows_now(copy).get(key) or {}))
                    continue
                out["posted" if r == "posted" else "unsure"] += r in ("posted", "unsure")
                if r == "unsure":
                    unsettled.append((key, row))
                continue
            if facts is False:  # read once, when the first row is about to post
                facts = gate_facts(pub, ctx)
                if facts is None:
                    out.setdefault("why", "GitHub couldn't be read to check for duplicates: nothing new is posted.")
                else:
                    facts.unsettled = unsettled
            g = gate_one(key, copy, pub, facts, judged, recent, fixed.get(key))
            if g != "post":
                out[g] = out.get(g, 0) + 1
                continue
            r = post_one(key, copy, pub, ctx)
            if r == "posted":
                after_post(key, copy, pub, facts, recent)
            elif r == "unsure":  # it may be on GitHub: the same problem in other words waits for its reconcile
                unsettled.append((key, rows_now(copy).get(key) or {}))
            if r == "stop":
                out["why"] = "Stopped: the level, the destination, the pause or GitHub's limit changed."
                return out
            if r == "pace":  # Triage's own cap: the rest of the everyday posts wait for the next hour, the batch's go on
                out.setdefault("why", "Triage's pace: at most 10 new issues an hour and 30 a day per repo; the rest wait.")
            if r == "bulk-pace":  # the batch's ceiling: its rest waits, everyday posts still go
                out.setdefault("why", f"The batch's pace: at most {tgh.BULK_HOUR} new issues an hour; the rest wait.")
            out[r if r in out else "waits"] += 1
    return out
