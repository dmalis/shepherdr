"""A reviewer that ends in an error waits for no one's go-ahead it doesn't need (dmalis/shepherdr#920).

Before, any error a task's one reviewer ended in was read as maybe its provider's refusal, and only the developer's own
`reviewed --go-ahead` started it again. Now its own log's error (provider.provider_cut, read by refusals.refusal, the
one classifier) decides, by what it is (the Assistant's answer on #920; docs/agents-and-terms.md, "A reviewer its
provider refused"):

- **An error known not to be a refusal** (an outage, a dropped connection, a server error, a crash): the same reviewer
  starts once more on its own, then the next reviewer CLI takes over on that commit, said on the task (its Reviewer
  line's notice) and the hand-in. With none left, the hand-in says "Not reviewed" (#503, #673) and nothing waits for a
  go-ahead; its merge still waits for the developer, since no reviewer judged its risk.
- **A limit, a sign-in, and anything nothing places** (a refusal, a content filter, unsure): the developer's, as
  before (review_without.refused, `--go-ahead` / `--without`). A limit with its reset time (the provider's own words,
  "try again at 5:00 PM") shows that time on the task page and stays stopped: passing it starts nothing, since the one
  launch gate (#754) starts an agent again after a provider's stop only on the developer's own word. Never on the
  other CLI: moving work to another provider to get past a limit is what both providers' terms forbid.

Several reviewers (review_slots.py) keep their own path. Nothing here reads plan usage or sign-in files, and nothing is
typed into an agent: only the reviewer's own session log Shepherdr already reads, and the sign-in check's last word."""

import datetime
import re

from .base import now

TRIES = 2   # starts of one CLI on one commit that end in a passing error before the next CLI takes over
CLI, OTHER = {"claude": "Claude Code", "codex": "Codex"}, {"codex": "claude", "claude": "codex"}


def cli_ready(agent):
    """Whether the other reviewer CLI can start here: installed, and not signed out by the last sign-in check (the
    scheduler's, every 15 minutes; only read, never run)."""
    from .settings import cli_here, cli_path
    return bool(cli_path(agent)) and cli_here(agent) not in ("signed-out", "missing")


def reset_at(words, at_ms):
    """When a limit's words ("Out of allowance until 5:00 PM", "until 17:30") say it resets, in ms, the next such time
    after at_ms (local time), or None when they give no time Herdr can be sure of (a date, a span, nothing)."""
    c = re.search(r"until (\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?\s*m\.?)?\.?$", str(words or ""), re.I)
    if not c or not (c[2] or c[3]) or int(c[1]) > (12 if c[3] else 23) or int(c[2] or 0) > 59:
        return None
    base = datetime.datetime.fromtimestamp(at_ms / 1000).replace(second=0, microsecond=0)
    then = base.replace(hour=int(c[1]) % 12 + 12 * (c[3].lower() == "p") if c[3] else int(c[1]), minute=int(c[2] or 0))
    return int((then + datetime.timedelta(days=then <= base)).timestamp() * 1000)


# ---- the next step after an error --------------------------------------------------------------------------------------

def own(s, t):
    from .review_records import reviewer_row
    return (t.get("review_reviewer") or reviewer_row(s, t) or {}).get("agent") or "claude"


def next_agent(s, t, sha):
    """The reviewer CLI the next start on sha runs: its own (fewer than TRIES passing errors on it), else the other one
    when it can start here and has had fewer too; None when none is left."""
    from collections import Counter
    from .review_records import launches
    done, first = Counter(x.get("agent") for x in launches(t) if x.get("sha") == sha and x.get("passing")
                          and not x.get("round_id") and not x.get("design")), own(s, t)
    return first if done[first] < TRIES else OTHER[first] if done[OTHER[first]] < TRIES and cli_ready(OTHER[first]) \
        else None


def reviewer(s, t, sha):
    """The {agent, command} the next start on sha runs, when it falls back to the other CLI; None: its own Reviewer
    line, as always."""
    from .settings import reviewer_command
    from . import review_sandbox
    agent, folder = next_agent(s, t, sha), t.get("worktree") or getattr(s, "loc", {}).get("folder")
    return {"agent": agent, "command": reviewer_command(agent, folder=folder, tmp=review_sandbox.folder_of(
        s, t, folder))} if agent and agent != own(s, t) else None


def started(s, t, row):
    """cmd_reviewed, once a start is confirmed: one on the other CLI after errors on its commit is kept on the task as
    `review_fallback` and said on its page (never for a start that may not have begun: review_records.unconfirmed)."""
    sha, kept = row.get("sha"), fallbacks(t)
    why = ([x["passing"] for x in t.get("review_launches") or [] if x.get("sha") == sha and x.get("passing")] or [None])[-1]
    if why and row.get("agent") != own(s, t) and not any(f.get("sha") == sha and f.get("to") == row["agent"] for f in kept):
        t["review_fallback"] = kept + [{"from": own(s, t), "to": row["agent"], "sha": sha, "why": why, "at": now()}]
        say(t, notice(t))


def say(t, text):
    """The task page's Reviewer notice (the service's reviewerNotice) for this run: what Herdr does instead; None clears."""
    t.update(review_notice={"text": text, "at": now()}) if text else t.pop("review_notice", None)


def fallbacks(t):
    """This run's fallbacks, oldest first."""
    return [f for f in t.get("review_fallback") or [] if isinstance(f, dict) and (f.get("at") or 0) >= (t.get("started") or 0)]


def ended(s, t, row, again):
    """cmd_reviewed, when the one reviewer's start ended in an error: reads it and keeps the next step on its launch row.
    -> (the words for the worker, its out) for the cases Herdr carries on itself, or None for the developer's (as
    before: sign-in, a limit, a refusal, unsure: a limit's reset time only shown on the task page)."""
    from .agents import REASONS
    from .provider import provider_cut, provider_error
    from .refusals import refusal, UNSURE
    # what the reviewer's own log says its turn ended on (no log or no error in it: unsure, a refusal), and when
    cut = (provider_cut(row["log"]) if row.get("log") else None) or {}
    said = cut.get("text"), cut.get("code"), cut.get("status")
    reason = refusal(*said) if cut else UNSURE
    if reason is not None:
        row["refused"], row["error"], row["signed_out"] = True, reason, reason == REASONS["signed_out"]
        # the next such time after the error itself (else after its start): shown, never a start (#754)
        if until := reset_at(reason, cut.get("at") or row.get("at") or now()):
            row["limit"] = {"reason": reason, "until": until}
            say(t, f"Reviewer: stopped by its provider's limit ({reason}), which resets at "
                   f"{datetime.datetime.fromtimestamp(until / 1000):%H:%M}. It stays stopped until you say to start it again.")
        return None
    row["passing"] = reason = provider_error(*said)["reason"] or "an error that passes"   # counted by next_agent: first
    agent, lead = next_agent(s, t, row.get("sha")), (f"{s.name(t)}: your reviewer {row.get('name')} (commit "
                                                     f"{str(row.get('sha'))[:7]}): an error that isn't a refusal ({reason})")
    if agent:
        return ((f"{lead}. It is no review round: Herdr starts it once more, run {again}.", {"failed": "an error"})
                if agent == row.get("agent") else (f"{lead}, twice on this commit, so Herdr falls back to {CLI[agent]}: "
                f"run {again} to start it. The task and its hand-in say so.", {"failed": "an error", "fallback": agent}))
    from .review_without import unreviewed
    first = (fallbacks(t) or [{}])[0].get("from")
    why = (f"its {CLI.get(row.get('agent'), 'own')} reviewer ended in an error that wasn't a refusal ({reason}) twice"
           + (f", after {CLI[first]} did too" if first else ", and no other reviewer CLI could take over"))
    unreviewed(s, t, row, why)
    say(t, f"Not reviewed: {why}.")
    return (f"{lead}, and no reviewer is left on this commit. Not reviewed, with no go-ahead: say ready (its card and "
            "pull request say so; its merge waits for the person)."), {"failed": "an error"}


# ---- said on the task and the hand-in ----------------------------------------------------------------------------------

def why_words(f):
    return f"{CLI[f['from']]}'s reviewer ended in an error that wasn't a refusal ({f.get('why')}) twice"


def notice(t):
    """The Reviewer line's notice while the newest fallback's commit is the task's: what runs instead and why."""
    from .settings import not_applied
    f = (fallbacks(t) or [None])[-1]
    return f and not_applied(f["from"], True, f["to"], f"{why_words(f)} on commit {f['sha'][:7]}")


def note(t):
    """The hand-in's line, or None (review_without's "Not reviewed" line says it all)."""
    from .review_without import by_herdr, holds
    kept = [] if by_herdr(holds(t)) else fallbacks(t)
    return kept and "; ".join(f"Reviewer: {why_words(f)}, so Herdr started {CLI[f['to']]} instead (commit "
                              f"{f['sha'][:7]})" for f in kept) + "."
