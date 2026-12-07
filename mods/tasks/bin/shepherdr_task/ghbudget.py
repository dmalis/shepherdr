"""GitHub's request limit (dmalis/shepherdr#201): the account's hourly budget, shared by every task, agent and tool
signed in to it (5000 REST calls an hour, and 5000 GraphQL points apart from it). Herdr's own reads slow down while
little is left, and none goes out once GitHub said the limit was reached, until the hour resets; a refusal for the
limit is never a task's failure (its merge waits for the reset, merge_gate.merge_now()).

What is left is read only from GitHub's documented answers: `gh api rate_limit` (which never counts against the limit)
and the GraphQL rateLimit field of Herdr's own batched read (github.pr_views()). Kept per machine in the store."""

import json
import os
import re
import time

from .base import now, run, json_dict
from . import durable, github

LIMIT = "GitHub's request limit"   # the words every wait for it starts with (merge_waits())
LOOK_EVERY = 5 * 60000              # how often the REST budget is read while Herdr reads GitHub (rate_limit is free)
SECONDARY_WAIT = 60000              # a secondary limit names no reset: GitHub's docs say wait at least a minute
LOW, VERY_LOW = 0.25, 0.10          # left of the hour's budget: reads twice, then four times as far apart
# gh's words for GitHub's refusal over the limit (REST: HTTP 403/429 "API rate limit exceeded"; GraphQL: "API rate
# limit already exceeded"; "You have exceeded a secondary rate limit")
WORDS = ("rate limit exceeded", "rate limit already exceeded", "secondary rate limit", "exceeded a rate limit",
         "http 429", "too many requests")


def path():
    return os.path.join(github.STORE, ".github-budget.json")


def read():
    return json_dict(path())


def write(d):
    p = path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        durable.write_json(p, d)
    except OSError:
        pass  # a read-only store: no budget kept, every call goes as before


def limited(err):
    """gh's error says GitHub refused for the request limit (primary or secondary), or it holds Herdr's own wait for it."""
    e = (err or "").lower()
    return LIMIT.lower() in e or any(w in e for w in WORDS)


# layer 8 (#832; Feedback 55b8129382): GitHub's own passing failure, which the same call a minute later gets past: its
# 5xx, no server for the request, a dropped or refused link. A 4xx is GitHub's no, never one of these.
PASSING = re.compile(r"\bhttp 5\d\d\b|\b50[0-4] (?:internal server error|bad gateway|service unavailable|gateway timeout)"
                     r"|no server is currently available|bad gateway|service unavailable|gateway time-?out"
                     r"|connection reset by peer|connection refused|i/o timeout|tls handshake timeout|unexpected eof"
                     r"|error connecting to api\.github\.com|could not resolve host|timed out waiting", re.I)


def transient(err):
    """gh's error is GitHub's passing failure (PASSING), not its no: the same call later goes through."""
    e = str(err or "")
    return bool(PASSING.search(e)) and not re.search(r"\bhttp 4\d\d\b", e, re.I)


def resource(args):
    """Which of the hour's budgets a gh call spends: "graphql" (gh pr/issue/repo commands, gh api graphql) or "core"
    (every other REST call: gh api <path>, gh run)."""
    a = [str(x) for x in args]
    if a[:1] in (["pr"], ["issue"], ["repo"]) or a[:2] == ["api", "graphql"]:
        return "graphql"
    return "core"


def free(args):
    return [str(x) for x in args[:2]] == ["api", "rate_limit"]


def secondary(err):
    """A refusal for GitHub's secondary limit (too many at once), not the hour's budget: it names no reset."""
    e = (err or "").lower()
    return limited(err) and LIMIT.lower() not in e and (
        "secondary" in e or not ("rate limit exceeded" in e or "rate limit already exceeded" in e))


def held(args):
    """The time (ms) its budget resets when GitHub said it ran out and the hour hasn't reset yet (or a secondary
    limit's minute, which holds every call), else None."""
    if free(args):
        return None
    d = read()
    until = max((d.get(resource(args)) or {}).get("until") or 0, d.get("secondary") or 0)
    return until if until > now() else None


def clock(ms):
    """A time for the person, in this machine's local time: 04:40."""
    return time.strftime("%H:%M", time.localtime(ms / 1000))


def wait_words(until=None):
    """The merge's wait, for its card and its agent: "GitHub's request limit: merging at 04:40"."""
    until = until or reset_at()
    return f"{LIMIT}: merging at {clock(until)}" if until else f"{LIMIT}: merging once it resets"


def held_err(until):
    return f"{LIMIT}: no call to GitHub until {clock(until)}, when its hourly limit resets"


def reset_at():
    """When the budget that ran out resets (ms), the later of the two; None while neither is out."""
    d = read()
    times = [(d.get(r) or {}).get("until") or 0 for r in ("core", "graphql")] + [d.get("secondary") or 0]
    later = max(times)
    return later if later > now() else None


def rate_limit():
    """GitHub's documented rate_limit answer ({"core": {...}, "graphql": {...}}), or None. Never counts against it."""
    from .github import GH
    try:
        r = run([GH, "api", "rate_limit"])
    except FileNotFoundError:
        return None
    try:
        res = json.loads(r.stdout).get("resources") if r.returncode == 0 else None
    except (ValueError, AttributeError):
        return None
    return res if isinstance(res, dict) else None


# dmalis/shepherdr#1166: GitHub's limits for a caller it doesn't know (gh signed out where it ran: 60 REST calls an hour,
# no GraphQL at all). Such an answer is a sign-in problem of that one caller, never the account's budget: kept, it held
# every signed-in call on the machine for an hour, the hour sliding on each retry.
ANON_CORE, ANON_GRAPHQL = 60, 0
SIGNED_OUT_HEAD = "gh isn't signed in to GitHub where it ran"
SIGNED_OUT = (f"{SIGNED_OUT_HEAD}, so GitHub answered as if signed out (60 calls an hour). "
              "Inside a task's sandbox on macOS gh can't read its sign-in from the keychain. Fix: run "
              "`gh auth login --insecure-storage` on this machine (gh then keeps its sign-in in its own config file), or "
              "give gh a GH_TOKEN; then run the step again.")


_MET = [0]       # when a gh call of this process last met a signed-out answer (ms): this process's own, never kept
MET_FOR = 60000  # how long after it a call that lost gh's words (pr_view()) still names it (signed_out_met())


def signed_out(err):
    """The words say gh isn't signed in where it ran (SIGNED_OUT), never gh's own "never signed in" (github.SETTLED)."""
    return SIGNED_OUT_HEAD in str(err or "")


def signed_out_met():
    """SIGNED_OUT when a gh call of this process met a signed-out answer within MET_FOR, else None: for a step whose read
    keeps no words of gh's (merge_gate's pr_view())."""
    return SIGNED_OUT if _MET[0] and now() - _MET[0] < MET_FOR else None


def anonymous(res, err=""):
    """GitHub's answer is the one for a caller it doesn't know: rate_limit's anonymous limits (core 60, or GraphQL 0), or
    the REST refusal that says signing in gives more."""
    res = res if isinstance(res, dict) else {}
    core, graphql = res.get("core") or {}, res.get("graphql") or {}
    return core.get("limit") == ANON_CORE or graphql.get("limit") == ANON_GRAPHQL or \
        "authenticated requests get a higher rate limit" in (err or "").lower()


def keep(res, d=None):
    """Notes what GitHub said is left ({"core": {"limit", "remaining", "reset" (s)}, ...}) in the budget file; a signed-out
    caller's answer (anonymous()) is never kept."""
    d = read() if d is None else d
    if anonymous(res):
        return d
    for name in ("core", "graphql"):
        r = res.get(name)
        if not isinstance(r, dict) or not isinstance(r.get("remaining"), int):
            continue
        b = d.setdefault(name, {})
        b.update({"limit": r.get("limit") or b.get("limit") or 5000, "remaining": r["remaining"], "at": now()})
        reset = int(r.get("reset") or 0) * 1000
        if reset:
            b["reset"] = reset
        if r["remaining"] <= 0 and reset > now():
            b["until"] = reset
        elif (b.get("until") or 0) > now() and r["remaining"] > 0:
            b.pop("until")  # it reset early, or a secondary wait is over
    write(d)
    return d


def refused(args, err):
    """GitHub refused a call for the limit: no call that spends the same budget goes out until it resets (read from
    rate_limit; a secondary limit, which names no reset: a minute for every call, kept apart from the budgets so a
    read showing some left can't end it early, and nothing asked meanwhile, rate_limit included).
    Returns the words the call fails with: its own err, or SIGNED_OUT when GitHub answered it as a caller it doesn't
    know (dmalis/shepherdr#1166): then nothing is kept and nothing held, the rest of the machine's calls go on."""
    name = resource(args)
    d = read()
    if anonymous(None, err):
        _MET[0] = now()
        return SIGNED_OUT
    if secondary(err):
        d["secondary"] = max(d.get("secondary") or 0, now() + SECONDARY_WAIT)
        write(d)
        return err
    res = rate_limit()
    if res and anonymous(res):
        _MET[0] = now()
        return SIGNED_OUT
    if res:
        d = keep(res, d)
    b = d.setdefault(name, {})
    if (b.get("until") or 0) <= now():
        b["until"] = now() + SECONDARY_WAIT
    write(d)
    return err


def look():
    """The REST budget read from GitHub every LOOK_EVERY while Herdr reads it (the tick's prefetch): free."""
    d = read()
    if now() - ((d.get("core") or {}).get("at") or 0) < LOOK_EVERY:
        return
    res = rate_limit()
    if res and not anonymous(res):
        keep(res, d)
    else:
        # couldn't say, or gh is signed out here (#1166: never the budget): asked again later, not every pass
        d.setdefault("core", {})["at"] = now()
        write(d)


def graphql_left(rl):
    """The GraphQL rateLimit field of Herdr's own query ({"limit", "remaining", "resetAt"}), noted."""
    if not isinstance(rl, dict) or not isinstance(rl.get("remaining"), int):
        return
    keep({"graphql": {"limit": rl.get("limit"), "remaining": rl["remaining"], "reset": (iso_ms(rl.get("resetAt")) or 0) // 1000}})


def iso_ms(text):
    """GitHub's time ("2026-11-28T04:40:00Z") in ms, or None."""
    import datetime
    try:
        return int(datetime.datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=datetime.timezone.utc).timestamp() * 1000)
    except ValueError:
        return None


def slow():
    """How many times further apart Herdr's reads of GitHub go now: 1, or 2 and 4 while little of either budget is left
    (LOW, VERY_LOW) until it resets."""
    d, factor = read(), 1
    for name in ("core", "graphql"):
        b = d.get(name) or {}
        if not b.get("limit") or not isinstance(b.get("remaining"), int) or (b.get("reset") or 0) <= now():
            continue
        left = b["remaining"] / b["limit"]
        factor = max(factor, 4 if left < VERY_LOW else 2 if left < LOW else 1)
    return factor


NO_WATCH = ("GitHub's request limit is the account's, shared by every task and agent: don't watch GitHub runs or checks "
            "yourself (no `gh run watch`, `gh pr checks --watch` or a loop that polls): after you say ready, Herdr reads your "
            "pull request's checks and tells you when one fails. A wait that must happen (a run outside your pull request) "
            "uses `--interval 60` or more.")


def brief_line(s, task):
    """dmalis/shepherdr#201: a task in a GitHub repo hears, in its brief, not to watch GitHub itself (a gh run watch polls
    every 3 s by default, several calls each time); None elsewhere."""
    if task.get("mode") != "worktree" or s.loc.get("kind") != "repo":
        return None
    known = (s.data.get("github") or {}).get("repo")
    return NO_WATCH if known or github.on_github(s.loc["folder"]) else None


def every(ms):
    """An interval between reads of GitHub, stretched while little of the budget is left (slow())."""
    return ms * slow()
