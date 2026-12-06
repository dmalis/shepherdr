"""Each reviewer of a round is recorded on its own (dmalis/shepherdr#730 slice 1, #725, #673; docs/specs/last-mile.md).

Upstream's several reviewers (3.2.26: Settings' reviewer.agents, a task's --set reviewer=claude,codex) run side by side,
and a round passes only when every one passes. Herdr starts and records each reviewer itself (review_records.py), so a
round with several is a set of slots, one per reviewer, fixed before the round starts (stamped with the brief and
checked again with its live Settings block: `t["review_reviewers"]`). Each slot keeps its own record: its agent and
model, the commit it read, what it covered (from the last commit it judged itself), its own whole words, verdict and
risk line, and its outcome:

- passed / must_fix: its own verdict line;
- failed: it ended before its findings, gave no verdict line, or its start was never confirmed (hc run timed out,
  or reviewed stopped mid-start and herdr-core can't show it). It is the person's at once, like a refusal: Herdr never
  starts a reviewer again on its own once any start of that slot was attempted (the Assistant's check: this removes
  the ban risk instead of guarding it). Only a slot with no start at all (`waiting`) gets its first start;
- refused: it ended in an error, which can be its provider refusing it. Herdr never starts it again on its own and no
  other reviewer stands in (AGENTS.md "Nothing that risks a ban"): the person says to try again (`--go-ahead`) or to go
  on without it (`--without`), each with their own words and the reviewer they are for named (`--reviewer <cli>`);
- missing: its CLI can't review here (not installed, not signed in, as the brief's live check found). Never a pass,
  never started without the person: their go-ahead checks it again first;
- waived: the person's recorded word to go on without it.

What is the person's outlives the round (`t["review_held"]`, per agent, this run): a later round never starts a refused,
failed or missing reviewer again without their --go-ahead, and one they said to go on without stays skipped, with their words.
A reviewer skipped on their word holds the merge for the person until it has judged the change itself (skipped()).

The round (`t["review_round"]`, saved with every slot waiting before any reviewer starts, so a crash mid-start loses
none) is recorded as one round (`t["reviews"]`, counted by review_ledger.rounds_used) only once every slot passed, found a
must-fix or was waived, and at least one gave a verdict: so a missing slot never passes and never uses up a round. Its
verdict is must fix when any slot's is; its risk line is risky when any slot's is or one gave none; a round with a
skipped reviewer is marked `waived`. One reviewer (today's default) never comes here: it keeps review_records' own
path, unchanged.

Nothing here types into a reviewer, answers its screens or retries a refused one: each slot is review_records.start's
own `hc run` of the brief's Reviewer line, read from its own log.
"""

import os
import re
import secrets

from .base import Fail, now
from . import review_continue
from . import review_records as rr


def _themselves():
    from .review_records import THEMSELVES   # SD-576: the person's go-ahead is their own command, never relayed
    return THEMSELVES


def rr_line_asked(s, t):
    from .review_records import line_asked   # #266 / dmalis/shepherdr#730: the line its prompt asks for
    return line_asked(s, t)

CLI = {"codex": "Codex", "claude": "Claude Code"}
SLOT_MAX = 40000   # a slot's own words, kept whole up to this (its log has the rest): a record stays readable
DONE = ("passed", "must_fix", "waived")
THEIRS = ("refused", "missing", "failed")   # the person's to retry or waive: never started again on its own
OUTCOME = {"passed": "passed", "must_fix": "found what must be fixed", "running": "still reviewing",
           "starting": "starting", "failed": "ended without a verdict",
           "refused": "stopped with an error (maybe refused by its provider)", "missing": "couldn't run here",
           "waived": "skipped on your word", "waiting": "not started yet"}
BUSY = "is still running"   # review_records.start's words for a terminal by that name: no try spent
DEFAULT_MODEL = "default"   # a Reviewer line with no model: its CLI's own default, not named in Settings


def hc_json(*args):
    """hc's JSON answer, by review_records' own path (the one hc every reviewer start and read goes through)."""
    from . import review_records
    return review_records.hc_json(*args)


def cli(agent):
    return CLI.get(agent, agent or "its CLI")


def agent_of(word):
    """The agent a --reviewer word names ("codex", "claude", "Claude Code"), or the word itself."""
    w = " ".join(str(word or "").lower().replace("-", " ").split())
    return {"claude code": "claude"}.get(w, w)


def _save(s):
    s.dirty = True
    if hasattr(s, "save"):
        s.save()


# ---- who reviews: fixed with the brief ---------------------------------------------------------------------------

def stamp(s, t):
    """Keeps the task's reviewers, one slot each, when it has several (its Settings block's Reviewer lines; a pick whose
    CLI can't review here is kept as missing, never dropped). One reviewer: nothing kept, review_records as before."""
    try:
        from .settings import reviewer_picks
        picks = reviewer_picks(s, t)
    except Exception:  # noqa: BLE001: a settings file that can't be read, a CLI not known: one reviewer, as before
        picks = []
    agents = []
    for p in picks:
        if p.get("agent") and p["agent"] not in agents:
            agents.append(p["agent"])
    if len(agents) < 2:
        t.pop("review_reviewers", None)
        return None
    try:
        from .settings import task_settings
        lines = task_settings(s, t)
    except Exception:  # noqa: BLE001
        lines = []
    t["review_reviewers"] = from_lines(agents, lines)
    return t["review_reviewers"]


def restamp(t, lines):
    """The brief's live Settings block (settings_block(live=True)) checked each CLI just now: the slots follow it, as
    one reviewer's review_reviewer does, so the brief and the round name the same reviewers."""
    agents = [x.get("agent") for x in t.get("review_reviewers") or [] if isinstance(x, dict)]
    if len(agents) > 1:
        t["review_reviewers"] = from_lines(agents, lines)


def runnable(x):
    """A Reviewer line whose command can start: never one Settings says can't (#601's cant_start, a too-old Codex)."""
    v = x.get("value") if isinstance(x.get("value"), dict) else {}
    return (str(x.get("label", "")).startswith("Reviewer") and bool(v.get("command")) and not x.get("cant_start")
            and "too old for Shepherdr" not in str(x.get("text") or ""))


def from_lines(agents, lines):
    rows = [x for x in lines if runnable(x)]
    out = []
    for a in agents:
        line = next((x for x in rows if x["value"].get("agent") == a), None)
        if line:
            out.append({"agent": a, "command": line["value"]["command"], "model": line["value"].get("model") or DEFAULT_MODEL})
            rows.remove(line)
        else:
            out.append({"agent": a, "why": cant_words(a, lines)})
    return out


def cant_words(agent, lines):
    """Settings' own sentence saying why agent can't review here, else a plain one."""
    notice = " ".join(str(x.get("notice") or "") for x in lines if str(x.get("label", "")).startswith("Reviewer"))
    said = next((w.strip() + "." for w in notice.split(".") if cli(agent) in w), None)
    return said or f"{cli(agent)} can't review here."


def live_command(s, t, agent):
    """(command, None, model) for agent's Reviewer line as Settings' live check finds it now (signed in, installed),
    else (None, why, None): the person's go-ahead starts nothing that check refuses, and its slot records the model of
    the command that runs (review round 3), never the one an earlier line named."""
    try:
        from .settings import task_settings
        lines = task_settings(s, t, live=True)
    except Exception as e:  # noqa: BLE001
        return None, f"Herdr couldn't read its settings ({e})", None
    line = next((x for x in lines if runnable(x) and x["value"].get("agent") == agent), None)
    if not line:
        return None, cant_words(agent, lines), None
    return line["value"]["command"], None, line["value"].get("model") or DEFAULT_MODEL


def several(t):
    """A task whose brief fixed several reviewers: its rounds go through slots."""
    return len([x for x in t.get("review_reviewers") or [] if isinstance(x, dict)]) > 1


def brief_words(t):
    """The brief's sentence for several reviewers, after review_records' own."""
    if not several(t):
        return ""
    names = " and ".join(cli(x.get("agent")) for x in t["review_reviewers"])
    return (f" You have {len(t['review_reviewers'])} reviewers ({names}, one per Reviewer line): Herdr starts them side by "
            "side on the same commit, each on its own, and records each one's own findings; never start any yourself. A "
            "round passes only when every one passes. One that stops before its findings, gives no verdict line, stops "
            "with an error (maybe its provider refusing it), never confirms its start or can't run here waits for the "
            "person (no round used): Herdr never starts it again on its own, and keeps the others' results.")


# ---- what is the person's, across rounds ---------------------------------------------------------------------------

def held(t):
    """{agent: {state, why, at, waived?}}: reviewers this run of the task that only the person's word starts again."""
    since = t.get("started") or 0
    return {a: h for a, h in (t.get("review_held") or {}).items() if isinstance(h, dict) and (h.get("at") or 0) >= since}


def hold_theirs(t, rnd):
    """Keeps each slot that is now the person's (refused, failed, missing, or skipped on their word) on the task,
    so no later round starts it again on its own."""
    h = dict(held(t))
    for x in rnd["slots"]:
        a = x.get("agent")
        if x.get("state") == "waived":
            h[a] = {"state": x.get("was") or "waived", "why": x.get("why"), "at": h.get(a, {}).get("at") or now(),
                    "waived": x.get("waived"), "round": rnd.get("round")}
        elif x in theirs(rnd) and a not in h:
            h[a] = {"state": x.get("state"), "why": x.get("why"), "at": now(), "round": rnd.get("round"),
                    **({"exit": x["exit"]} if x.get("exit") else {})}
    if h:
        t["review_held"] = h


def says(words, agent):
    low = str(words or "").lower()
    return agent in low or cli(agent).lower() in low


def named(mine, words, what, picked, slots):
    """The one slot the person's word is for: the reviewer named with --reviewer (always, with several reviewers),
    waiting for the person. One word, one reviewer: review round 3, so a go-ahead or a skip is never stretched over
    a reviewer it wasn't given for. Their words never name another reviewer. Nothing changes on a Fail."""
    waiting = " and ".join(f"{cli(x.get('agent'))} (--reviewer {x.get('agent')})" for x in mine)
    picked = list(dict.fromkeys(agent_of(p) for p in picked or [] if str(p).strip()))
    if not picked:
        raise Fail(f"This task has several reviewers: say which one the person's word is for, with --reviewer <cli> "
                   f"beside their words. Waiting for the person: {waiting}. Ask them which, if their words don't say. "
                   "Nothing was changed.")
    if len(picked) > 1:
        raise Fail(f"--reviewer once: the person's word goes to one reviewer at a time, kept on that reviewer. For "
                   f"{' and '.join(cli(p) for p in picked)}, run the command once for each, with their words for it "
                   "(the same words, when they said it for both: e.g. \"Try both again\"). Nothing was changed.")
    p = picked[0]
    x = next((x for x in mine if x.get("agent") == p), None)
    if not x:
        raise Fail(f"{cli(p)} isn't waiting for the person, so there's nothing to {what} for it. Waiting for the "
                   f"person: {waiting or 'none'}. Nothing was changed.")
    others = [y.get("agent") for y in slots if y.get("agent") != p and says(words, y.get("agent"))]
    if others:
        raise Fail(f"The person's words name {cli(others[0])}, and --reviewer is {cli(p)}: their word for one reviewer "
                   f"never names another. Ask them about {cli(p)} on its own (or keep words that name no reviewer, "
                   "such as \"Try it again\"), and give --reviewer for it. Nothing was changed.")
    return [x]


def waived_on(s, t, wt, head, carried):
    """Ready's explicit path for a round with a reviewer skipped on the person's word (review round 3): the newest
    round of this run that speaks for head (on it, Herdr's restack of it, or one that carries over to it) was decided
    without one reviewer and the others found nothing to fix. It is no pass (passed_for never counts it): ready takes it
    only by the person's word, its hand-in says so (note) and its merge waits for them (review_risk)."""
    from . import review_ledger
    if not head:
        return False
    for r in reversed(review_ledger.rounds_this_run(t)):
        h = r.get("head")
        if not h:
            continue
        if h == head or head in review_ledger.moved_reviewed(t, {h}) or (bool(wt) and os.path.isdir(wt) and carried(s, t, wt, {h}, head)):
            return bool(r.get("waived")) and r.get("verdict") == "clear"
    return False


def skipped(t):
    """The reviewers this run skipped on the person's word that haven't judged the change since ([agent]): while there
    is one, its merge waits for the person (review_risk.policy). One that judged since read on from the last commit it
    judged itself (judged_last), so it read all it had missed."""
    from .review_ledger import rounds_this_run
    recs = [r for r in rounds_this_run(t) if r.get("slots")]
    out = []
    for i, r in enumerate(recs):
        for x in r["slots"]:
            a = x.get("agent")
            if x.get("outcome") == "waived" and a not in out and not any(
                    y.get("agent") == a and y.get("outcome") in ("passed", "must_fix") for later in recs[i + 1:]
                    for y in later["slots"]):
                out.append(a)
    return out


# ---- the round ---------------------------------------------------------------------------------------------------

def current(t):
    """The open round with several reviewers, or None."""
    r = t.get("review_round")
    return r if isinstance(r, dict) and r.get("state") == "open" else None


def row_of(t, slot):
    from .review_records import launches
    return next((x for x in launches(t) if slot.get("launch") and x.get("id") == slot["launch"]), None)


def judged_last(t, wt, sha, agent):
    """The newest recorded round on another commit, still here, that this reviewer judged itself (passed, or found a
    must-fix): it reads on from there. None: it judged none, so it reads the whole change."""
    from .review_records import git
    for r in reversed(t.get("reviews") or []):
        if not (isinstance(r, dict) and r.get("slots") and r.get("head") and r["head"] != sha):
            continue
        if any(x.get("agent") == agent and x.get("outcome") in ("passed", "must_fix") for x in r["slots"]) \
                and git(wt, "cat-file", "-e", r["head"] + "^{commit}")[0]:
            return r
    return None


def covered_words(t, wt, sha, last):
    from .review_records import fork_of
    if last:
        return f"what changed since {last['head'][:7]} ({last['head'][:7]}..{sha[:7]})"
    base = t.get("base") or "main"
    fork = fork_of(wt, base, sha)
    return f"the whole change against {base} ({fork[:7]}..{sha[:7]})" if fork else f"commit {sha[:7]}"


def begin(s, t, wt, sha, round_no, rounds, context=None, note=None, final=False, answer=None, go_ahead=None, picked=None):
    """Starts every slot of a new round on sha that may start. Returns the round. A slot the person holds (refused,
    missing, skipped on their word) isn't started, nor one the brief's check found can't run here; one that can't start
    is marked so (the others keep running). go_ahead, picked: the person's word to try again, and the reviewers it is
    for (each checked again by Settings' live check first)."""
    from .review_records import last_round
    last = last_round(t, wt, sha, final)
    rnd = {"id": "rr-" + secrets.token_hex(6), "sha": sha, "round": round_no, "at": now(), "state": "open",
           "covered": covered_words(t, wt, sha, last), **({"final": True} if final else {}),
           **({"context": str(context)} if context else {}), **({"note": str(note)} if note else {}),
           "slots": [{"slot": i + 1, "agent": x.get("agent"), **({"model": x["model"]} if x.get("model") else {}),
                      **({"command": x["command"]} if x.get("command") else {"why": x.get("why")})}
                     for i, x in enumerate(r for r in t["review_reviewers"] if isinstance(r, dict))]}
    h = held(t)
    was = {}   # dmalis/shepherdr#775: what the person's word took off hold, put back as it was if it can't start
    if go_ahead:
        # the person's --go-ahead after a round that ended with reviewers of theirs: only those they name start again
        mine = [x for x in rnd["slots"] if x.get("agent") in h]
        go = named(mine, go_ahead, "try again", picked, rnd["slots"])
        cmds = [live_command(s, t, x.get("agent")) for x in go]
        for x, (cmd, why, _) in zip(go, cmds):
            if not cmd:
                raise Fail(f"{cli(x.get('agent'))} still can't review here: {why} Nothing was started; tell the person.")
        for x, (cmd, _, model) in zip(go, cmds):
            was[x.get("agent")] = h.pop(x.get("agent"), None)
            x.update(command=cmd, model=model, go_ahead=go_ahead)   # whole (dmalis/shepherdr#598)
            x.pop("why", None)
        t["review_held"] = h
    for x in rnd["slots"]:
        w = h.get(x.get("agent"))
        if w and w.get("waived"):
            x.update(state="waived", waived=w["waived"], was=w.get("state"), why=w.get("why"))
        elif w:
            x.update(state=w.get("state") if w.get("state") in THEIRS else "refused",
                     why=(w.get("why") or OUTCOME["refused"]) + f" (round {w.get('round')}; only the person starts it again)")
        elif not x.get("command"):
            x.update(state="missing", why=x.get("why") or f"{cli(x.get('agent'))} can't review here.")
        else:
            x["state"] = "waiting"
    if all(x.get("state") == "waived" for x in rnd["slots"]):
        raise Fail(f"{s.name(t)}: the person said to go on without every one of its reviewers, so Herdr starts none: say "
                   "ready. To have it reviewed after all, only on their word, they run reviewed with --go-ahead \"<their "
                   "own words>\" --reviewer <cli>" + _themselves() + ".")
    t["review_round"] = rnd
    _save(s)   # every slot waiting, on disk before any reviewer starts: a crash mid-start loses none (start_waiting)
    go = [x for x in rnd["slots"] if x.get("state") == "waiting"]
    first = launch(s, t, wt, rnd, rounds, go, answer=answer)
    back = {x.get("agent"): was[x.get("agent")] for x in rnd["slots"] if was.get(x.get("agent"))
            and x.get("state") == "failed" and not x.get("unsure")}
    if back:
        t["review_held"] = {**held(t), **back}   # refused stays refused, its exit kept: only a start that began replaces it
    if go and not any(x.get("state") in ("running", "starting") or x.get("unsure") for x in rnd["slots"]) and first:
        t.pop("review_round", None)   # an unconfirmed start keeps its round: it may have begun
        s.dirty = True
        raise first   # nothing started (no base here, a reviewer by that name already running): no round, as before
    for x in rnd["slots"]:
        if x.get("agent") in back:
            x.update(state=back[x["agent"]].get("state"), why=back[x["agent"]].get("why"),
                     **({"exit": back[x["agent"]]["exit"]} if back[x["agent"]].get("exit") else {}))
    hold_theirs(t, rnd)
    s.dirty = True
    return rnd


def launch(s, t, wt, rnd, rounds, which, answer=None, go_ahead=None):
    """Starts these slots on the round's commit, each with the command its brief's check fixed (never looked up again
    here), each reading on from the last commit it judged itself, saved as starting (with its launch id) before its
    `hc run`. Returns the first Fail when a start failed, else None."""
    first = None
    for sl in which:
        if not sl.get("command"):
            sl.update(state="missing", why=sl.get("why") or f"{cli(sl.get('agent'))} can't review here.")
            continue
        last = judged_last(t, wt, rnd["sha"], sl.get("agent"))
        lid = "rv-" + secrets.token_hex(6)
        name = f"{s.ref(t).lower()}-review" + (f"-{sl['slot']}" if sl["slot"] > 1 else "")
        for k in ("why", "text", "verdict", "risk", "ask_first", "log", "by", "judged_at", "waived", "was", "blocked",
                  "cut", "unsure", "quiet_since", "exit", "continued", "fresh_why"):
            sl.pop(k, None)
        # dmalis/shepherdr#1149: whether this reviewer continues its last session is decided once, here, and saved with the
        # slot before its `hc run`, so a start that stopped half way is adopted with it (pending) and read as a resumed turn
        again = review_continue.plan(s, t, last, rnd["sha"], sl.get("agent"), bool(rnd.get("final")), note=rnd.get("note"),
                                     answer=answer)
        sl.update(state="starting", launch=lid, name=name, at=now(), tries=int(sl.get("tries") or 0) + 1,
                  tried=(sl.get("tried") or [])[-4:] + [lid], covered=covered_words(t, wt, rnd["sha"], last),
                  **review_continue.row_note(again))
        if go_ahead:
            sl["go_ahead"] = go_ahead   # whole (dmalis/shepherdr#598)
        _save(s)
        try:
            row = rr.start(s, t, wt, rnd["sha"], rnd["round"], rounds, rnd.get("context"), rnd.get("note"),
                           bool(rnd.get("final")), answer=answer, reviewer={"agent": sl.get("agent"), "command": sl["command"]},
                           slot=sl["slot"], launch_id=lid, last=last, plan=again)
        except Fail as e:
            first = first or e
            if isinstance(e, rr.Unsure):
                # maybe it started: the person's at once, never started again on its own (the Assistant's check)
                sl.update(state="failed", unsure=True,
                          why=f"{cli(sl.get('agent'))} didn't confirm its start (Herdr couldn't tell whether it began)")
                continue
            sl.update(state="failed", why=f"it didn't start: {str(e)[:300]}")
            continue
        row.update(slot=sl["slot"], round_id=rnd["id"], **({"go_ahead": sl["go_ahead"]} if sl.get("go_ahead") else {}))
        sl.update(state="running", launch=row["id"], name=row["name"], at=row["at"],
                  **{k: row[k] for k in ("continued", "fresh_why") if row.get(k)})   # dmalis/shepherdr#1149
    s.dirty = True
    return first


def pending(s, t, rnd, sl):
    """The launch row of a slot left "starting" with none kept (a crash mid-start), as herdr-core and its own log say
    now: its terminal by its launch id's label (live preferred, else ended), else the log its first message names.
    -> the row (no address and no log: nothing known of it), or None when herdr-core didn't answer the lookup."""
    got = hc_json("ls", "--label", f"shepherdr.review={sl.get('launch')}")
    if not isinstance(got, dict):
        return None
    found = got.get("terminals") or []
    k = next((x for x in found if x.get("state") == "live"), None) or next(iter(found), None)
    tmp = t.get("tmp")
    prompt = os.path.join(tmp, f"review-{sl['launch']}.md") if tmp else None
    row = {"id": sl["launch"], "sha": rnd["sha"], "round": rnd["round"], "agent": sl.get("agent"), "name": sl.get("name"),
           "address": (k or {}).get("address"), "at": sl.get("at") or now(), "state": "running",
           "command": sl.get("command"), "prompt": prompt if prompt and os.path.isfile(prompt) else None,
           "cwd": t.get("worktree"), **rr_line_asked(s, t), "slot": sl["slot"], "round_id": rnd["id"], "adopted": True,
           **({"final": True} if rnd.get("final") else {}),
           **{x: sl[x] for x in ("continued", "fresh_why") if sl.get(x)}}   # dmalis/shepherdr#1149: saved before its start
    resumed = (sl.get("continued") or {}).get("log")
    if resumed and os.path.isfile(resumed):
        row["log"] = resumed   # a resumed session's log names an earlier launch first: its turn is read by this one's id
    if not k:
        from .review_records import answer_of
        _, why, log = answer_of(s, t, row, None)
        if log:
            row["log"] = log   # it ran: its log says how it ended
    return row


def unconfirmed(t, rnd):
    """Its slots left "starting" with no launch row kept (a crash mid-start): the next reviewed reads each one."""
    return [x for x in rnd["slots"] if x.get("state") == "starting" and x.get("launch") and not row_of(t, x)]


def adopt(s, t, rnd, sl):
    """A slot saved as starting whose `reviewed` stopped before its launch row was kept (a crash mid-start): a reviewer
    herdr-core or its own log knows is read on like any launch (one that ended in an error is refused). Anything else
    (the lookup failed, nothing found) is the person's at once, "didn't confirm its start": never started again on its
    own (the Assistant's check: no retry path at all, rather than one that guards a refused reviewer)."""
    row = pending(s, t, rnd, sl)
    if row is None or (not row.get("address") and not row.get("log")):
        sl.update(state="failed", unsure=True,
                  why=f"{cli(sl.get('agent'))} didn't confirm its start (Herdr stopped while starting it)")
        s.dirty = True
        return None
    t.setdefault("review_launches", []).append(row)
    del t["review_launches"][:-20]
    sl["state"] = "running"
    s.dirty = True
    return row


def whole(rec):
    """A slot's own words: its whole answer up to SLOT_MAX (review_records.collect keeps it for slots), else the
    record's text. -> (text, cut)."""
    words = str(rec.get("whole") or rec.get("text") or "")
    if len(words) <= SLOT_MAX:
        return words, False
    return words[:SLOT_MAX] + f"\n\n(… cut at {SLOT_MAX:,} characters: the rest is in its log …)", True


def step(s, t, rnd, note=None):
    """Reads each running slot's reviewer (review_records.collect). Returns [(row, k, slot)] of those that gave their
    answer, to be ended once their result is saved."""
    done = []
    for sl in rnd["slots"]:
        if sl.get("state") == "starting" and not row_of(t, sl):
            adopt(s, t, rnd, sl)
        elif sl.get("state") == "starting":
            sl["state"] = "running"
        if sl.get("state") != "running":
            continue
        row = row_of(t, sl)
        if not row:
            sl.update(state="failed", why="Herdr lost its launch")
            continue
        if row.get("state") == "failed":   # marked by a worker's restart (still_running_words)
            sl.update(state="refused" if row.get("refused") else "failed", why=rr.WHY.get(row.get("why"), row.get("why")))
            continue
        rec, why, k = rr.collect(s, t, row, note)
        if rec:
            v = rec.get("verdict")
            text, cut = whole(rec)
            sl.update(state={"clear": "passed", "must_fix": "must_fix"}.get(v, "failed"), text=text, verdict=v,
                      log=rec.get("log"), by=rec.get("by"), judged_at=now(), **({"cut": True} if cut else {}),
                      **({"risk": rec["risk"]} if "risk" in rec else {}),
                      **({"ask_first": rec["ask_first"]} if "ask_first" in rec else {}),
                      **({"vision_seen": rec["vision_seen"]} if rec.get("vision_seen") else {}))
            if v is None:
                sl["why"] = "it gave no Verdict line"
            from .settings import reviewer_ran
            reviewer_ran(t, row.get("agent"))
            done.append((row, k, sl))
        elif why == "waiting":
            continue
        elif why == "an error":
            row["refused"] = True
            sl.update(state="refused", why=rr.WHY[why], **({"exit": row["exit"]} if row.get("exit") else {}))
        else:
            sl.update(state="failed", why=rr.WHY.get(why, why), **({"exit": row["exit"]} if row.get("exit") else {}))
    s.dirty = True
    return done


def start_waiting(s, t, wt, rnd, rounds):
    """Starts each slot with no start at all yet (a crash between two starts left it waiting): its first start. Never
    one that was started once: that is the person's (the Assistant's check). Returns the slots started."""
    go = [x for x in rnd["slots"] if x.get("state") == "waiting" and not x.get("launch")]
    if go:
        launch(s, t, wt, rnd, rounds, go)
    return [x for x in go if x.get("state") == "running"]


def complete(rnd):
    """Every slot passed, found a must-fix or was waived, and one gave a verdict."""
    return (all(x.get("state") in DONE for x in rnd["slots"])
            and any(x.get("state") in ("passed", "must_fix") for x in rnd["slots"]))


def record(t, rnd):
    """The round as one record (t["reviews"] gets it from review_records, which numbers it): every slot's own words,
    whole, its verdict (must fix when any slot's is) and its risk line (risky when any slot's is, or one gave none). A
    round with a skipped reviewer is `waived`: its merge waits for the person (skipped())."""
    judged = [x for x in rnd["slots"] if x.get("state") in ("passed", "must_fix")]
    waived = [x for x in rnd["slots"] if x.get("state") == "waived"]
    verdict = "must_fix" if any(x["state"] == "must_fix" for x in judged) else "clear"
    texts = []
    for x in rnd["slots"]:
        head = f"{cli(x.get('agent'))} (reviewer {x['slot']}): {OUTCOME.get(x.get('state'), x.get('state'))}"
        texts.append(head + (f" (“{x['waived']}”)" if x.get("waived") else "") + (f"\n{x['text']}" if x.get("text") else ""))
    # #266: every code round's prompt asks for the risk line; one slot without it holds as a yes, as one reviewer's does
    risks = [x.get("risk") for x in judged]
    yes = [x for x in judged if isinstance(x.get("risk"), dict) and x["risk"].get("risky")]
    risk = (None if not all(isinstance(r, dict) for r in risks) else
            {"risky": True, "why": "; ".join(f"{cli(x.get('agent'))}: {x['risk'].get('why') or 'yes'}" for x in yes)[:300]}
            if yes else {"risky": False})
    # each slot's text is its own whole answer (whole()): joined as it is, never cut a second time
    rec = {"round": None, "result": "report", "text": "\n\n".join(texts), "head": rnd["sha"], "launch": rnd["id"],
           "verdict": verdict, "at": now(), "by": ", ".join(x.get("by") or "" for x in judged),
           "covered": rnd.get("covered"), "slots": [slot_record(x, rnd) for x in rnd["slots"]],
           **({"waived": [x.get("agent") for x in waived]} if waived else {}),
           **({"final": True} if rnd.get("final") else {}),
           **({"note": " ".join(rnd["note"].split())[:2000]} if rnd.get("note") else {})}
    from .review_continue import words as continued_words   # dmalis/shepherdr#1149
    said = continued_words(rec)
    if said:
        rec["continued_words"] = said
    seen = next((x["vision_seen"] for x in judged if x.get("vision_seen")), None)
    if seen:
        rec["vision_seen"] = seen
    if waived or any("risk" in x for x in judged):
        rec["risk"] = risk
    if any("ask_first" in x for x in judged):
        # dmalis/shepherdr#730: every item any reviewer named; one that gave no line (or none asked) holds as a yes
        named = [x.get("ask_first") for x in judged]
        rec["ask_first"] = None if not all(isinstance(a, list) for a in named) else \
            list(dict.fromkeys(i for a in named for i in a))
    rnd["state"] = "recorded"
    rnd.pop("context", None)
    return rec


def slot_record(x, rnd):
    """What a round keeps of each slot: agent and model, commit, coverage, its own findings, verdict and outcome."""
    return {k: v for k, v in {"slot": x.get("slot"), "agent": x.get("agent"), "model": x.get("model") or DEFAULT_MODEL,
                              "head": rnd["sha"], "covered": x.get("covered") or rnd.get("covered"),
                              "outcome": x.get("state"), "verdict": x.get("verdict"), "findings": x.get("text"),
                              "cut": x.get("cut"), "launch": x.get("launch"), "why": x.get("why"), "was": x.get("was"),
                              "waived": x.get("waived"), "log": x.get("log"), "exit": x.get("exit"),
                              "continued": x.get("continued"), "fresh_why": x.get("fresh_why"),   # dmalis/shepherdr#1149
                              **({"risk": x["risk"]} if "risk" in x else {}),
                              **({"ask_first": x["ask_first"]} if "ask_first" in x else {})}.items()
            if v is not None or k == "verdict" or k == "ask_first"}


def advance(s, t, wt, rnd, args, rounds, again, ht, head, out):
    """`reviewed` with a round open: the person's word first (--go-ahead starts only the reviewers --reviewer names
    again, --without skips them), then each running slot read and its result saved (one with no findings is the
    person's at once), and any with no start at all yet (a crash between two starts) given its first start.
    -> (rec, words, ended): rec, the round's record once complete (review_records numbers, keeps and reports it;
    ended() ends each slot's reviewer after it is saved and says how), else None and what reviewed says."""
    from .review_records import end
    go = " ".join(str(getattr(args, "go_ahead", None) or "").split())
    without = getattr(args, "without", None)
    picked = getattr(args, "reviewer", None)
    # one reviewer a command (review round 3): the person's word for one that waits for them goes through while another
    # still runs (named() refuses a reviewer that doesn't wait for them)
    if without is not None:
        if waive(s, t, rnd, without, head, picked) == "all":
            hold_theirs(t, rnd)
            s.dirty = True
            out.update(without=True, head=head)
            return None, (f"{s.name(t)}: recorded the person's word to go on without review (\"{t['review_without']['words']}\"): "
                          f"no reviewer of round {rnd.get('round')} gave its findings ({outcomes(rnd['slots'])}). It uses no "
                          "round. Say ready: its card and its pull request's description say that no review ran and why, "
                          "and it waits for the person to merge it."), None
    elif getattr(args, "go_ahead", None) is not None:
        # the person's to start again: refused, failed, missing, or skipped on their word (one reviewer a command:
        # a second's go-ahead while the round is still open)
        mine = theirs(rnd) + [x for x in rnd["slots"] if x.get("state") == "waived"]
        if not (go and mine):
            raise Fail("--go-ahead is only for a reviewer that waits for the person (stopped with an error, can't run here, "
                       f"ended without a verdict, or skipped on their word), with the person's own words to try again: run {again}.")
        mine = named(mine, go, "try again", picked, rnd["slots"])
        cmds = [live_command(s, t, x.get("agent")) for x in mine]
        for x, (cmd, why, _) in zip(mine, cmds):
            if not cmd:
                raise Fail(f"{cli(x.get('agent'))} still can't review here: {why} Nothing was started; tell the person.")
        h = held(t)
        before = [(x, dict(x), h.get(x.get("agent"))) for x in mine]   # dmalis/shepherdr#775: kept if it can't start
        for x, (cmd, _, model) in zip(mine, cmds):
            x.update(tries=0, command=cmd, model=model)
            for k in ("waived", "was", "why"):
                x.pop(k, None)
            h.pop(x.get("agent"), None)
        t["review_held"] = h
        first = launch(s, t, wt, rnd, rounds, mine, answer=None, go_ahead=go)
        for x, old, hx in before:
            if x.get("state") == "failed" and not x.get("unsure"):
                x.clear()
                x.update(old)   # refused stays refused, its exit kept: only a start that began replaces it
                if hx:
                    t["review_held"] = {**held(t), x.get("agent"): hx}
        if not any(x.get("state") == "running" for x in mine) and first:
            s.dirty = True
            _save(s)
            raise first
    done = step(s, t, rnd, getattr(args, "report", None))
    _save(s)   # each slot's result is kept before its reviewer is ended or started again
    how, gone = [], set()

    def end_one(row, k):
        if row.get("id") in gone:
            return
        gone.add(row.get("id"))
        e = end(row, k)
        how.append(f"{row.get('name')} " + {"ended": "ended", "gone": "had ended",
                                            "left": f"left running on a later turn (`hc kill {row.get('name')}` once it rests)"}[e])
    for row, k, sl in done:
        if sl.get("state") == "failed":
            end_one(row, k)   # no verdict: ended now (at rest only); the person decides whether it starts again
    start_waiting(s, t, wt, rnd, rounds)
    hold_theirs(t, rnd)
    rec = record(t, rnd) if complete(rnd) else None
    if rec is None:
        _save(s)

    def ended():
        for row, k, _ in done:
            end_one(row, k)
        return "; ".join(how) or "each ended as its result came in"
    if rec:
        return rec, None, ended
    said = ended()
    out.update(slots=outcomes(rnd["slots"]), waiting=[x.get("name") for x in rnd["slots"] if x.get("state") == "running"])
    return None, status_words(s, t, rnd, again, ht) + (f" ({said}.)" if done else ""), None


# ---- the person's word on a slot that is theirs -------------------------------------------------------------------

def theirs(rnd):
    """The slots only the person retries or waives: refused, failed (any start that gave no findings) and missing."""
    return [x for x in rnd["slots"] if x.get("state") in THEIRS]


def waive(s, t, rnd, words, head, picked=None):
    """`reviewed --without "<the person's words>" --reviewer <cli>` with a round open: the slots --reviewer names are
    skipped on their word. When no slot gave a verdict, the whole hand-in goes without review (review_without, as with
    one reviewer), naming the commit and any risk an earlier round of this run found."""
    words = " ".join(str(words or "").split())   # the person's words, kept whole (dmalis/shepherdr#598)
    if not words:
        raise Fail("--without takes the person's own words, as they said to go on without that reviewer "
                   "(e.g. --without \"Go on without Claude Code\" --reviewer claude).")
    mine = theirs(rnd)
    if not mine:
        raise Fail("No reviewer of this round is waiting for the person (none was refused, none is missing, and none "
                   "ended without a verdict), so there's nothing to go on without: run reviewed.")
    for x in named(mine, words, "go on without", picked, rnd["slots"]):
        x.update(state="waived", waived=words, waived_at=now(), was=x.get("state"))
    if any(x.get("state") in ("passed", "must_fix", "running", "starting", "waiting") for x in rnd["slots"]) or theirs(rnd):
        return None   # judged by another, one still at work, or one still the person's: the round goes on
    # no reviewer judged it: the hand-in goes without review, as the person said (review_without's record)
    from .review_ledger import rounds_this_run
    risky = next((r["risk"] for r in reversed(rounds_this_run(t)) if isinstance(r.get("risk"), dict)
                  and r["risk"].get("risky")), None)
    t["review_without"] = {"at": now(), "head": head, "words": words, "sha": rnd["sha"], "round": rnd["id"],
                           "slots": outcomes(rnd["slots"], plain=True),
                           **({"risk": risky.get("why") or "yes"} if risky else {})}
    rnd["state"] = "waived"
    rnd.pop("context", None)
    return "all"


# ---- words -------------------------------------------------------------------------------------------------------

def outcomes(slots, plain=False):
    """"Codex passed; Claude Code stopped with an error (maybe refused by its provider)": each slot, plain words.
    plain: a skipped one says what it had done first ("couldn't run here, then skipped on your word")."""
    def said(x):
        w = x.get("outcome") or x.get("state")
        was = f"{OUTCOME.get(x['was'], x['was'])}, then " if w == "waived" and x.get("was") and plain else ""
        return f"{cli(x.get('agent'))} {was}{OUTCOME.get(w, w)}"
    return "; ".join(said(x) for x in slots if isinstance(x, dict))


def flags(x):
    return f"--reviewer {x.get('agent')}"


def status_words(s, t, rnd, again, ht, lead=None):
    """What reviewed says of an open round: each slot, and the one next step."""
    from .wait_words import wait_line
    head = lead or (f"{s.name(t)}: review round {rnd.get('round')} on commit {rnd['sha'][:7]}"
                    + (" (the final check)" if rnd.get("final") else "")
                    + f" (no round recorded yet): {outcomes(rnd['slots'])}.")
    running = [x for x in rnd["slots"] if x.get("state") in ("running", "starting")]
    mine = theirs(rnd)
    parts = [head]
    if running:
        waits = ", then ".join(wait_line(x.get("name"), ht) for x in running)
        parts.append(f"Wait for {'it' if len(running) == 1 else 'each'} with {waits}; then run {again} again: Herdr records "
                     "each one's own findings. A start screen (trust, hooks, imports or sign-in) is the person's to answer: "
                     "tell them \"Your reviewer is waiting on a startup screen; answer it in its terminal\", and never press "
                     "keys in it yourself.")
    if mine:
        who = " and ".join(f"{cli(x.get('agent'))} ({x.get('why') or OUTCOME.get(x.get('state'))})" for x in mine)
        kept = [x for x in rnd["slots"] if x.get("state") in ("passed", "must_fix")]
        one = len(mine) == 1
        which = flags(mine[0]) if one else f"--reviewer <{' or '.join(str(x.get('agent')) for x in mine)}>"
        parts.append(f"{who} {'is' if one else 'are'} the person's: Herdr doesn't start {'it' if one else 'them'} again on "
                     "its own and no other reviewer stands in"
                     + (f"; it keeps {' and '.join(cli(x.get('agent')) + chr(39) + 's' for x in kept)} result" if kept else "")
                     + ". No round is used. " + ("" if running else
                     "Ask the person with your question tool, saying what failed, and offer two choices"
                     + ("" if one else ", for each reviewer") + ". Try again: once they say so, they run "
                     f"{again[:-1]} --go-ahead \"<their own words>\" {which}`{_themselves()} (only the reviewer named starts again, "
                     "once Settings finds it can run" + ("" if one else "; one reviewer a command, their words for it")
                     + "). Go on without it: once they say so, run "
                     f"{again[:-1]} --without \"<their own words>\" {which}`"
                     + (" (the round is decided by the others, and its merge waits for the person)." if kept or running
                        or len(rnd['slots']) > len(mine) else
                        " (no reviewer judged it: it is handed in without review, and the person merges it).")))
    return " ".join(parts)


def note(t):
    """The hand-in's line (card details, pull request): each reviewer's outcome on this run's newest round, open or
    recorded, when it had several; else None."""
    from .review_ledger import rounds_this_run
    rec = next((r for r in reversed(rounds_this_run(t)) if r.get("slots")), None)
    rnd = current(t)
    if rnd and (rnd.get("at") or 0) >= (t.get("started") or 0) and (not rec or (rnd.get("at") or 0) > (rec.get("at") or 0)):
        return (f"Reviewers (round {rnd.get('round')}, commit {rnd['sha'][:7]}, not finished): "
                f"{outcomes(rnd['slots'], plain=True)}.")
    if not rec:
        return None
    line = f"Reviewers (round {rec.get('round')}, commit {str(rec.get('head') or '')[:7]}): {outcomes(rec['slots'], plain=True)}."
    waived = [x for x in rec["slots"] if x.get("waived")]
    if waived:
        line += f" Skipped on the person's word: “{waived[0]['waived']}”."
    if skipped(t):
        line += (f" {' and '.join(cli(a) for a in skipped(t))} hasn't judged the change since it was skipped, so its "
                 "merge waits for the person.")
    return line


def show_lines(t):
    out = []
    rnd = t.get("review_round")
    if isinstance(rnd, dict) and rnd.get("state") == "open":
        out.append(f"review round {rnd.get('round')} open on {rnd['sha'][:7]}: {outcomes(rnd['slots'])}")
    from .review_records import records
    rec = next((r for r in reversed(records(t)) if r.get("slots")), None)
    if rec:
        out.append(f"reviewers of round {rec.get('round')} ({str(rec.get('head') or '')[:7]}): {outcomes(rec['slots'], plain=True)}")
    h = held(t)
    if h:
        out.append("waits for the person: " + "; ".join(
            f"{cli(a)} ({'skipped on their word' if x.get('waived') else OUTCOME.get(x.get('state'), x.get('state'))})"
            for a, x in h.items()))
    return out


# ---- as recorded (dmalis/shepherdr#775) ----------------------------------------------------------------------------
# One reader of a task's review state this run, for everyone it is told to: each reviewer's newest outcome (an open
# round's slots, else the newest recorded round's, plus the reviewers the person holds; with one reviewer, its newest
# record or failed launch), in one vocabulary. "Passed" and "no findings" are only ever a recorded pass. The worker's
# ask (asks.cmd_ask), the landing decision request (landing.request) and a hand-up card (needs.cmd_alert) read it.

# the words for each state, plain (OUTCOME's vocabulary, with "not signed in" told apart)
WORDS = {"passed": "passed", "must_fix": "found what must be fixed", "failed": "ended without a verdict",
         "refused": "refused (it stopped with an error, maybe its provider refusing it)", "missing": "couldn't run here",
         "signed_out": "not signed in", "waived": "skipped on the person's word", "running": "still reviewing",
         "starting": "still reviewing", "waiting": "not started yet"}
JUDGED = ("passed", "must_fix")


def _kind(state, why):
    if state == "missing" and "signed in" in str(why or "").lower():
        return "signed_out"
    return state


def _row(agent, state, why=None, exit_=None):
    return {"agent": agent, "state": _kind(state, why), "why": " ".join(str(why or "").split()).rstrip(" .") or None,
            **({"exit": exit_} if isinstance(exit_, dict) else {})}


def reviewers(t):
    """[{agent, state, why, exit?}]: each reviewer of this run's newest review, as recorded. [] before any."""
    from .review_ledger import rounds_this_run
    since = t.get("started") or 0
    recs = [r for r in rounds_this_run(t) if isinstance(r, dict)]
    out = []
    if several(t):
        rec = next((r for r in reversed(recs) if r.get("slots")), None)
        rnd = current(t)
        if rnd and (rnd.get("at") or 0) >= since and (not rec or (rnd.get("at") or 0) > (rec.get("at") or 0)):
            out = [_row(x.get("agent"), x.get("state"), x.get("why"), x.get("exit")) for x in rnd["slots"]]
        elif rec:
            out = [_row(x.get("agent"), x.get("outcome"), x.get("why"), x.get("exit")) for x in rec["slots"]]
        for a, h in held(t).items():
            row = next((x for x in out if x["agent"] == a), None)
            if row is None:
                out.append(_row(a, "waived" if h.get("waived") else h.get("state"), h.get("why"), h.get("exit")))
        return out
    # one reviewer: its newest record, unless a launch after it ended without one
    from .review_records import launches
    rec = recs[-1] if recs else None
    rows = [x for x in launches(t) if isinstance(x, dict) and not x.get("design") and (x.get("at") or 0) >= since]
    last = rows[-1] if rows else None
    agent = (last or {}).get("agent") or ((t.get("review_reviewer") or {}).get("agent")) or "claude"
    if last and last.get("state") == "failed" and (not rec or (last.get("at") or 0) > (rec.get("at") or 0)):
        from .review_records import WHY
        state = "refused" if last.get("refused") or last.get("why") in ("an error", "unconfirmed") else "failed"
        return [_row(agent, state, WHY.get(last.get("why"), last.get("why")), last.get("exit"))]
    if last and last.get("state") == "running" and (not rec or (last.get("at") or 0) > (rec.get("at") or 0)):
        return [_row(agent, "running")]
    if rec and rec.get("result") == "report":
        v = rec.get("verdict")
        return [_row(agent, {"clear": "passed", "must_fix": "must_fix"}.get(v, "failed"),
                     None if v else "it gave no Verdict line")]
    return []


def said_as_recorded(x):
    """One reviewer as recorded: "Claude Code ended without a verdict (it ended with no words; ran 40 s)"."""
    w = WORDS.get(x["state"], x["state"] or "unknown")
    why = [x["why"]] if x.get("why") and x["state"] in ("failed", "missing", "waived") else []
    e = x.get("exit") or {}
    if e.get("ran_s") is not None:
        why.append(f"ran {e['ran_s']} s")
    if e.get("status"):
        why.append(f"Herdr says {e['status']}")
    if e.get("tail"):
        why.append(f"its last words: “{e['tail']}”")
    return f"{cli(x['agent'])} {w}" + (f" ({'; '.join(why)})" if why else "")


def recorded(t):
    """Every reviewer as recorded, one line ("Codex passed; Claude Code ended without a verdict (…)"), or None."""
    xs = reviewers(t)
    return "; ".join(said_as_recorded(x) for x in xs) if xs else None


def all_passed(t):
    xs = reviewers(t)
    return bool(xs) and all(x["state"] in ("passed", "waived") for x in xs) and any(x["state"] == "passed" for x in xs)


def none_judged(t):
    xs = reviewers(t)
    return bool(xs) and not any(x["state"] in JUDGED for x in xs)


# A claim that a review passed (dmalis/shepherdr#775, #832): a verdict whose subject is the review or a reviewer ("@"),
# never "pass" about something else in the sentence ("an agent could pass as you", "test_repo passes"). Chosen: read the
# words around the verdict; turned down: any pass word beside the reviewer's name, which refused honest hand-ins.
NAMED = re.compile(r"\b(?:claude(?: code)?|codex)\b", re.I)
HANDED = r"(?!(?: (?:it|them|this|that))? (?:along|on to|over to|back to|to)\b)"   # "passed along two findings"
# a bare "pass" right after a singular review word is a noun ("the review pass", "the reviewer pass found one more")
NOUN = r"(?<!\breview pass)(?<!\breviewer pass)(?<!\bverdict pass)"
VERDICT = (rf"(?<![-\w])(?:pass(?:ed|es|{NOUN}){HANDED}|approve[ds]|found nothing|nothing to fix|no (?:must-fix )?findings"
           r"|clean(?= ?(?:[.,;:!?)]|$)))(?![-\w])")
WHO = r"(?:@|\b(?:reviews?|reviewers?|reviewed|verdicts?|findings)\b)(?:['’]s)?"
# the only words that may stand between that subject and its verdict, a "(…)" aside too
LINK = (r"(?:[ :,(]|\([^()]*\)|(?:(?:\d+|\w+ly|a|an|the|its|it|this|that|one|two|both|all|round|rounds|look|result|report"
        r"|has|have|had|is|was|are|were|did|also|then|just|came|back|ended|finished|returned|reported|said|says|gave|got"
        r"|found|with|as|recorded|and|final|last|own|change|work|diff|branch|commit)\b)|(?<=review )of the (?:\w+ )?\w+)*")
CLAIM = re.compile(rf"{WHO}{LINK}{VERDICT}|\blgtm\b"
    # "no findings" with no other subject: it opens the sentence, or says how it landed
    r"|(?:^[ (\"“]*(?:(?:result|outcome|round \d+): |there (?:are|were) |it (?:had|has|found) )?|\b(?:merged|landed"
    r"|handed in) with )no (?:must-fix )?findings|no (?:must-fix )?findings in (?:the )?review"
    # "passed review", "passed Codex's review", "approved by Codex" (not "would pass review")
    rf"|(?<!would )(?<!could )(?<!can )(?<!to ){VERDICT}(?: (?:it|this|the change))?(?:,? (?:by|from|per|says) (?:the )?{WHO}"
    r"| (?:the |its )?(?:@(?:['’]s)? )?(?:review\b|@)(?= ?(?:$|[.,;:!?)]|round|with|and)))"
    # "Codex read the diff and approved it for merge": the sentence's reviewer is still its subject
    r"|^[ (\"“]*(?:the )?(?:@|review\w*)[^;]*?(?:,| (?:and|but|then)\b) (?:it )?(?:\w+ly )?(?:(?:passed|approved)"
    rf"(?:(?: (?:it|this|the (?:change|fix|work))\b){HANDED}| ?(?=$|[.,;]|with\b))|found nothing\b|gave it a pass\b)", re.I)
# "didn't pass", "never passed", "not approved", "no review has approved": no claim
NEG = re.compile(r"\bno\s+$|\b(not|never|didn't|did not|doesn't|isn't|wasn't|hasn't|cannot|can't|won't|without|before)\W+(\w+\W+)?$",
                 re.I)
REVIEW = re.compile(r"\b(review|reviews|reviewer|reviewers|reviewed|verdict|verdicts|findings)\b", re.I)
LAND = re.compile(r"\b(merge|merged|merging|land|lands|landing|ship|hand it in|accept)\b", re.I)


def _names(agent):
    return [n for n in {agent, CLI.get(agent, agent), CLI.get(agent, agent).split()[0]} if n]


def _mentions(text, agent):
    return any(re.search(rf"\b{re.escape(n)}\b", text, re.I) for n in _names(agent))


def false_claims(t, *texts, said=None):
    """The reviewers that texts say passed (or found nothing) while their recorded outcome is something else: a sentence
    with a CLAIM (not negated) that names the reviewer, or names a review and no reviewer at all (then every unpassed
    one). said: a list given each such sentence as (its text's index, the sentence). [] when the record has no
    reviewers, or every claim holds."""
    every = reviewers(t)
    xs = [x for x in every if x["state"] != "passed"]
    if not xs:
        return []
    out = []
    for i, text in enumerate(texts):
        # never split at ":": "Claude Code: passed" keeps its reviewer's name. A new line ends a sentence unless it
        # carries on a wrapped one (a lower-case start)
        for part in re.split(r"(?<=[.!?;])\s+|\s+[—–]\s+|\n(?!\s*[a-z])", str(text or "")):
            part = " ".join(re.sub(r"^\s*(?:[-*+•>#]+|\d+[.)])\s+", "", part).split())
            read = NAMED.sub("@", re.sub(r"[*`]", "", part))
            if all(NEG.search(read[:m.start()]) for m in CLAIM.finditer(read)):
                continue
            named = [x for x in xs if _mentions(part, x["agent"])] or (
                xs if REVIEW.search(part) and not any(_mentions(part, x["agent"]) for x in every) else [])
            out += [x["agent"] for x in named if x["agent"] not in out]
            if named and said is not None:
                said.append((i, part))
    return out


def unpassed_choices(t, choices):
    """The choices that name an unpassed reviewer's review ("Land on Claude's review"): a merge choice names a review
    only when it passed; one that names a review and no reviewer, only when every one passed. "Try Claude's review
    again" is no merge choice. -> [(choice, agent)]."""
    every = reviewers(t)
    xs = [x for x in every if x["state"] != "passed"]
    out = []
    for c in choices or []:
        c = str(c or "")
        if not (REVIEW.search(c) and LAND.search(c)):
            continue
        named = [x for x in xs if _mentions(c, x["agent"])]
        if not named and xs and not any(_mentions(c, x["agent"]) for x in every):
            named = xs
        if named:
            out.append((c, named[0]["agent"]))
    return out


def told_wrong(t, name, texts, choices=()):
    """Words for a Fail when texts or choices tell a review other than as recorded, else None. They quote each sentence
    read as a claim; texts may be {field: text}, then they name its field too."""
    fields, said = list(texts) if isinstance(texts, dict) else [], []
    bad = false_claims(t, *(texts.values() if fields else texts), said=said)
    picks = unpassed_choices(t, choices)
    if not bad and not picks:
        return None
    what = []
    if bad:
        what.append(f"it says {' and '.join(cli(a) for a in bad)} passed or found nothing")
    if picks:
        what.append(f"the choice “{picks[0][0]}” names a review that didn't pass")
    quoted = "; ".join((f"its {fields[i]} says " if fields else "") + f"“{words}”" for i, words in said)
    return (f"{name}: {', and '.join(what)}, but Shepherdr recorded: {recorded(t)}.{f' Read as that claim: {quoted}.' if said else ''} Say each reviewer as recorded (quote "
            "`shepherdr-task show`), and offer a merge choice that names a review only when that review passed; with "
            "none passed, say it wasn't reviewed. Nothing was sent.")


def ask_words(t):
    """The line a worker's ask and a decision request carry, when a review isn't all passed: what Shepherdr recorded
    for each reviewer, and that none judged it when none did. None while there is nothing to tell."""
    if not reviewers(t) or all_passed(t):
        return None
    return (f"Review as Shepherdr recorded it: {recorded(t)}."
            + (" No reviewer gave a verdict, so it wasn't reviewed." if none_judged(t) else ""))
