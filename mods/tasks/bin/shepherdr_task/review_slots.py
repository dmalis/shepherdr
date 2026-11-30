"""Each reviewer of a round is recorded on its own (dmalis/shepherdr#730 slice 1, #725, #673; fork/specs/last-mile.md).

Upstream's several reviewers (3.2.26: Settings' reviewer.agents, a task's --set reviewer=claude,codex) run side by side,
and a round passes only when every one passes. Herdr starts and records each reviewer itself (review_records.py), so a
round with several is a set of slots, one per reviewer, fixed before the round starts (stamped with the brief and
checked again with its live Settings block: `t["review_reviewers"]`). Each slot keeps its own record: its agent and
model, the commit it read, what it covered, its own words, verdict and risk line, and its outcome:

- passed / must_fix: its own verdict line;
- failed: it ended before its findings, gave no verdict line, or didn't start. It is started again on its own once,
  on the round's commit, and the round waits for it; after that it is the person's;
- refused: it ended in an error, which can be its provider refusing it. Herdr never starts it again on its own and no
  other reviewer stands in (AGENTS.md "Nothing that risks a ban"): the person says to try again (`--go-ahead`) or to go
  on without it (`--without`), each recorded with their own words, naming that reviewer when more than one waits;
- missing: its CLI can't review here (not installed, not signed in). Never a pass: the person's, as a refusal is;
- waived: the person's recorded word to go on without it.

What is the person's outlives the round (`t["review_held"]`, per agent, this run): a later round never starts a refused
or missing reviewer again without their --go-ahead, and one they said to go on without stays skipped, with their words.

The round (`t["review_round"]`, saved before each reviewer starts, so a crash mid-start loses none) is recorded as one
round (`t["reviews"]`, counted by commands.rounds_used) only once every slot passed, found a must-fix or was waived,
and at least one gave a verdict: so a missing slot never passes and never uses up a round. Its verdict is must fix when
any slot's is; its risk line is risky when any slot's is or one gave none; a round with a skipped reviewer is marked
`waived`, and its merge waits for the person (review_risk.hold_words). One reviewer (today's default) never comes here:
it keeps review_records' own path, unchanged.

Nothing here types into a reviewer, answers its screens or retries a refused one: each slot is review_records.start's
own `hc run` of the brief's Reviewer line, read from its own log.
"""

import os
import secrets

from .base import Fail, hc_json, now

CLI = {"codex": "Codex", "claude": "Claude Code"}
WORDS_MAX = 500
TRIES = 2   # a failed slot is started again on its own once; after that only on the person's word
DONE = ("passed", "must_fix", "waived")
THEIRS = ("refused", "missing")   # the person's to retry or waive
OUTCOME = {"passed": "passed", "must_fix": "found what must be fixed", "running": "still reviewing",
           "starting": "starting", "failed": "stopped before its findings",
           "refused": "stopped with an error (maybe refused by its provider)", "missing": "couldn't run here",
           "waived": "skipped on your word", "waiting": "not started yet"}
BUSY = "is still running"   # review_records.start's words for a terminal by that name: no try spent


def cli(agent):
    return CLI.get(agent, agent or "its CLI")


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
    notice = " ".join(str(x.get("notice") or "") for x in lines if str(x.get("label", "")).startswith("Reviewer"))
    out = []
    for a in agents:
        line = next((x for x in rows if x["value"].get("agent") == a), None)
        if line:
            out.append({"agent": a, "command": line["value"]["command"],
                        **({"model": line["value"]["model"]} if line["value"].get("model") else {})})
            rows.remove(line)
        else:
            said = next((w.strip() + "." for w in notice.split(".") if cli(a) in w), None)
            out.append({"agent": a, "why": said or f"{cli(a)} can't review here."})
    return out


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
            "round passes only when every one passes. One that stops before its findings or gives no verdict line is "
            "started again on its own (no round used); one that stops with an error (maybe its provider refusing it) or "
            "can't run here waits for the person, and Herdr keeps the others' results.")


# ---- what is the person's, across rounds ---------------------------------------------------------------------------

def held(t):
    """{agent: {state, why, at, waived?}}: reviewers this run of the task that only the person's word starts again."""
    since = t.get("started") or 0
    return {a: h for a, h in (t.get("review_held") or {}).items() if isinstance(h, dict) and (h.get("at") or 0) >= since}


def hold_theirs(t, rnd):
    """Keeps each slot that is now the person's (refused, missing, failed twice, or skipped on their word) on the task,
    so no later round starts it again on its own."""
    h = dict(held(t))
    for x in rnd["slots"]:
        a = x.get("agent")
        if x.get("state") == "waived":
            h[a] = {"state": x.get("was") or "waived", "why": x.get("why"), "at": h.get(a, {}).get("at") or now(),
                    "waived": x.get("waived"), "round": rnd.get("round")}
        elif x in theirs(rnd) and a not in h:
            h[a] = {"state": x.get("state"), "why": x.get("why"), "at": now(), "round": rnd.get("round")}
    if h:
        t["review_held"] = h


def named(mine, words, what):
    """Which of the slots waiting for the person their words are about: the only one, or each whose CLI they name."""
    if len(mine) == 1:
        return mine
    low = str(words or "").lower()
    keys = {"codex": ("codex",), "claude": ("claude",)}
    got = [x for x in mine if any(k in low for k in keys.get(x.get("agent"), (str(x.get("agent") or "").lower(),)))]
    if not got:
        names = " and ".join(cli(x.get("agent")) for x in mine)
        raise Fail(f"{names} both wait for the person, and their words don't say which one to {what}: ask them which, and "
                   "give their words naming it (e.g. \"Try Codex again\"). Nothing was changed.")
    return got


# ---- the round ---------------------------------------------------------------------------------------------------

def current(t):
    """The open round with several reviewers, or None."""
    r = t.get("review_round")
    return r if isinstance(r, dict) and r.get("state") == "open" else None


def row_of(t, slot):
    from .review_records import launches
    return next((x for x in launches(t) if slot.get("launch") and x.get("id") == slot["launch"]), None)


def begin(s, t, wt, sha, round_no, rounds, context=None, note=None, final=False, answer=None, go_ahead=None):
    """Starts every slot of a new round on sha that may start. Returns the round. A slot the person holds (refused,
    missing, skipped on their word) isn't started; one that can't start is marked so (the others keep running)."""
    from .review_records import fork_of, last_round
    last = last_round(t, wt, sha, final)
    fork = None if last else fork_of(wt, t.get("base") or "main", sha)
    covered = (f"what changed since {last['head'][:7]} ({last['head'][:7]}..{sha[:7]})" if last else
               f"the whole change against {t.get('base') or 'main'} ({fork[:7]}..{sha[:7]})" if fork else f"commit {sha[:7]}")
    rnd = {"id": "rr-" + secrets.token_hex(6), "sha": sha, "round": round_no, "at": now(), "state": "open",
           "covered": covered, **({"final": True} if final else {}),
           **({"context": str(context)} if context else {}), **({"note": str(note)} if note else {}),
           "slots": [{"slot": i + 1, "agent": x.get("agent"), **({"model": x["model"]} if x.get("model") else {}),
                      **({"command": x["command"]} if x.get("command") else {"why": x.get("why")})}
                     for i, x in enumerate(r for r in t["review_reviewers"] if isinstance(r, dict))]}
    h = held(t)
    if go_ahead:
        # the person's --go-ahead after a round that ended with reviewers of theirs: only those they name start again
        mine = [x for x in rnd["slots"] if x.get("agent") in h]
        for x in named(mine, go_ahead, "try again"):
            h.pop(x.get("agent"), None)
            x["go_ahead"] = go_ahead[:2000]
        t["review_held"] = h
    for x in rnd["slots"]:
        w = h.get(x.get("agent"))
        if not w:
            continue
        if w.get("waived"):
            x.update(state="waived", waived=w["waived"], was=w.get("state"), why=w.get("why"))
        else:
            x.update(state=w.get("state") if w.get("state") in THEIRS else "refused", tries=TRIES,
                     why=(w.get("why") or OUTCOME["refused"]) + f" (round {w.get('round')}; only the person starts it again)")
    if all(x.get("state") == "waived" for x in rnd["slots"]):
        raise Fail(f"{s.name(t)}: the person said to go on without every one of its reviewers, so Herdr starts none: say "
                   "ready. To have it reviewed after all, only on their word, run reviewed with --go-ahead \"<their own "
                   "words, naming the reviewer>\".")
    t["review_round"] = rnd
    _save(s)   # the round and each slot's launch id are on disk before any reviewer starts
    go = [x for x in rnd["slots"] if not x.get("state")]
    first = launch(s, t, wt, rnd, rounds, go, answer=answer)
    if go and not any(x.get("state") in ("running", "starting") for x in rnd["slots"]) and first:
        t.pop("review_round", None)
        s.dirty = True
        raise first   # nothing started (no base here, a reviewer by that name already running): no round, as before
    hold_theirs(t, rnd)
    s.dirty = True
    return rnd


def launch(s, t, wt, rnd, rounds, which, answer=None, go_ahead=None):
    """Starts these slots on the round's commit, each saved as starting (with its launch id) before its `hc run`.
    Returns the first Fail when a start failed, else None."""
    from . import review_records as rr
    first = None
    for sl in which:
        if not sl.get("command"):
            sl["command"] = command_now(s, t, sl.get("agent"))
        if not sl.get("command"):
            sl.update(state="missing", why=sl.get("why") or f"{cli(sl.get('agent'))} can't review here.")
            continue
        lid = "rv-" + secrets.token_hex(6)
        name = f"{s.ref(t).lower()}-review" + (f"-{sl['slot']}" if sl["slot"] > 1 else "")
        for k in ("why", "text", "verdict", "risk", "log", "by", "done_at", "waived", "was"):
            sl.pop(k, None)
        sl.update(state="starting", launch=lid, name=name, at=now(), tries=int(sl.get("tries") or 0) + 1)
        if go_ahead:
            sl["go_ahead"] = go_ahead[:2000]
        _save(s)
        try:
            row = rr.start(s, t, wt, rnd["sha"], rnd["round"], rounds, rnd.get("context"), rnd.get("note"),
                           bool(rnd.get("final")), answer=answer, reviewer={"agent": sl.get("agent"), "command": sl["command"]},
                           slot=sl["slot"], launch_id=lid)
        except Fail as e:
            first = first or e
            if BUSY in str(e):
                sl["tries"] -= 1   # its old reviewer still at rest by that name: no try spent, started next time
            sl.update(state="failed", why=f"it didn't start: {str(e)[:300]}")
            continue
        row.update(slot=sl["slot"], round_id=rnd["id"], **({"go_ahead": sl["go_ahead"]} if sl.get("go_ahead") else {}))
        sl.update(state="running", launch=row["id"], name=row["name"], at=row["at"])
    s.dirty = True
    return first


def command_now(s, t, agent):
    """The Reviewer line's command for agent in the task's settings now (its CLI installed since), or None."""
    try:
        from .settings import task_settings
        lines = task_settings(s, t)
    except Exception:  # noqa: BLE001
        return None
    line = next((x for x in lines if runnable(x) and x["value"].get("agent") == agent), None)
    return line["value"]["command"] if line else None


def adopt(s, t, rnd, sl):
    """A slot saved as starting whose `reviewed` stopped before its launch row was kept (a crash mid-start): its
    reviewer, if it started, is found by its launch id's label and read on; else it didn't start."""
    got = hc_json("ls", "--label", f"shepherdr.review={sl.get('launch')}") or {}
    k = next((x for x in got.get("terminals") or [] if x.get("state") == "live"), None)
    if not k:
        sl.update(state="failed", why="it didn't start (Herdr stopped while starting it)")
        return None
    tmp = t.get("tmp")
    prompt = os.path.join(tmp, f"review-{sl['launch']}.md") if tmp else None
    row = {"id": sl["launch"], "sha": rnd["sha"], "round": rnd["round"], "agent": sl.get("agent"), "name": sl.get("name"),
           "address": k.get("address"), "at": sl.get("at") or now(), "state": "running", "command": sl.get("command"),
           "prompt": prompt if prompt and os.path.isfile(prompt) else None, "cwd": t.get("worktree"),
           "risk_line": True, "slot": sl["slot"], "round_id": rnd["id"], "adopted": True,
           **({"final": True} if rnd.get("final") else {})}
    t.setdefault("review_launches", []).append(row)
    del t["review_launches"][:-20]
    sl["state"] = "running"
    s.dirty = True
    return row


def step(s, t, rnd, note=None):
    """Reads each running slot's reviewer (review_records.collect). Returns [(row, k, slot)] of those that gave their
    answer, to be ended once their result is saved."""
    from . import review_records as rr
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
            sl.update(state={"clear": "passed", "must_fix": "must_fix"}.get(v, "failed"), text=rec["text"], verdict=v,
                      log=rec.get("log"), by=rec.get("by"), done_at=now(),
                      **({"risk": rec["risk"]} if "risk" in rec else {}),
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
            sl.update(state="refused", why=rr.WHY[why])
        else:
            sl.update(state="failed", why=rr.WHY.get(why, why))
    s.dirty = True
    return done


def restart_failed(s, t, wt, rnd, rounds):
    """Starts again, on its own, each failed slot not yet tried twice. Returns the slots started."""
    again = [x for x in rnd["slots"] if x.get("state") == "failed" and int(x.get("tries") or 0) < TRIES]
    if again:
        launch(s, t, wt, rnd, rounds, again)
    return [x for x in again if x.get("state") == "running"]


def complete(rnd):
    """Every slot passed, found a must-fix or was waived, and one gave a verdict."""
    return (all(x.get("state") in DONE for x in rnd["slots"])
            and any(x.get("state") in ("passed", "must_fix") for x in rnd["slots"]))


def record(t, rnd):
    """The round as one record (t["reviews"] gets it from review_records, which numbers it): every slot's own words,
    each kept whole as its log gave it, its verdict (must fix when any slot's is) and its risk line (risky when any
    slot's is, or one gave none). A round with a skipped reviewer is `waived`: its merge waits for the person."""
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
    # each slot's text is already its log's kept answer (review_log.kept): joined whole, never cut a second time
    rec = {"round": None, "result": "report", "text": "\n\n".join(texts), "head": rnd["sha"], "launch": rnd["id"],
           "verdict": verdict, "at": now(), "by": ", ".join(x.get("by") or "" for x in judged),
           "covered": rnd.get("covered"), "slots": [slot_record(x, rnd) for x in rnd["slots"]],
           **({"waived": True} if waived else {}),
           **({"final": True} if rnd.get("final") else {}),
           **({"note": " ".join(rnd["note"].split())[:2000]} if rnd.get("note") else {})}
    seen = next((x["vision_seen"] for x in judged if x.get("vision_seen")), None)
    if seen:
        rec["vision_seen"] = seen
    if waived or any("risk" in x for x in judged):
        rec["risk"] = risk
    rnd["state"] = "recorded"
    rnd.pop("context", None)
    return rec


def slot_record(x, rnd):
    """What a round keeps of each slot: agent and model, commit, coverage, its own findings, verdict and outcome."""
    return {k: v for k, v in {"slot": x.get("slot"), "agent": x.get("agent"), "model": x.get("model"), "head": rnd["sha"],
                              "covered": rnd.get("covered"), "outcome": x.get("state"), "verdict": x.get("verdict"),
                              "findings": x.get("text"), "launch": x.get("launch"), "why": x.get("why"),
                              "was": x.get("was"), "waived": x.get("waived"), "log": x.get("log"),
                              **({"risk": x["risk"]} if "risk" in x else {})}.items() if v is not None or k == "verdict"}


def advance(s, t, wt, rnd, args, rounds, again, ht, head, out):
    """`reviewed` with a round open: the person's word first (--go-ahead starts only the slots it names again, --without
    skips them), then each running slot read, its result saved, a failed one ended and started again on its own.
    -> (rec, words, ended): rec, the round's record once complete (review_records numbers, keeps and reports it;
    ended() ends each slot's reviewer after it is saved and says how), else None and what reviewed says."""
    from .review_records import end
    go = " ".join(str(getattr(args, "go_ahead", None) or "").split())
    without = getattr(args, "without", None)
    running = [x for x in rnd["slots"] if x.get("state") in ("running", "starting")]
    if without is not None or getattr(args, "go_ahead", None) is not None:
        if running:
            from .wait_words import wait_line
            raise Fail(f"Your reviewer {running[0].get('name')} is still running (commit {rnd['sha'][:7]}): wait for it with "
                       f"{wait_line(running[0].get('name'), ht)}, then run {again}. --go-ahead and --without are only for "
                       "a reviewer that waits for the person.")
    if without is not None:
        if waive(t, rnd, without, head) == "all":
            hold_theirs(t, rnd)
            s.dirty = True
            out.update(without=True, head=head)
            return None, (f"{s.name(t)}: recorded the person's word to go on without review (\"{t['review_without']['words']}\"): "
                          f"no reviewer of round {rnd.get('round')} gave its findings ({outcomes(rnd['slots'])}). It uses no "
                          "round. Say ready: its card and its pull request's description say that no review ran and why, "
                          "and it waits for the person to merge it."), None
    elif getattr(args, "go_ahead", None) is not None:
        mine = theirs(rnd)
        if not (go and mine):
            raise Fail("--go-ahead is only for a reviewer that waits for the person (stopped with an error, can't run here, "
                       f"or failed twice), with the person's own words to try again: run {again}.")
        mine = named(mine, go, "try again")
        h = held(t)
        for x in mine:
            x["tries"] = 0
            h.pop(x.get("agent"), None)
        t["review_held"] = h
        first = launch(s, t, wt, rnd, rounds, mine, answer=None, go_ahead=go)
        if not any(x.get("state") == "running" for x in mine) and first:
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
            end_one(row, k)   # no verdict: ended now, so the same name can start again on its own
    restart_failed(s, t, wt, rnd, rounds)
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
    """The slots only the person retries or waives: refused, missing, and failed ones tried twice."""
    return [x for x in rnd["slots"] if x.get("state") in THEIRS
            or (x.get("state") == "failed" and int(x.get("tries") or 0) >= TRIES)]


def waive(t, rnd, words, head):
    """`reviewed --without "<the person's words>"` with a round open: the slots it names (the only one, or each whose
    CLI their words name) are skipped on their word. When no slot gave a verdict, the whole hand-in goes without
    review (review_without, as with one reviewer)."""
    words = " ".join(str(words or "").split())[:WORDS_MAX]
    if not words:
        raise Fail("--without takes the person's own words, as they said to go on without that reviewer "
                   "(e.g. --without \"Go on without Claude Code\").")
    mine = theirs(rnd)
    if not mine:
        raise Fail("No reviewer of this round is waiting for the person (none was refused, none is missing, and none "
                   "failed twice), so there's nothing to go on without: run reviewed.")
    for x in named(mine, words, "go on without"):
        x.update(state="waived", waived=words, waived_at=now(), was=x.get("state"))
    if any(x.get("state") in ("passed", "must_fix") for x in rnd["slots"]) or theirs(rnd):
        return None
    # no reviewer judged it: the hand-in goes without review, as the person said (review_without's record)
    t["review_without"] = {"at": now(), "head": head, "words": words, "sha": rnd["sha"], "round": rnd["id"],
                           "slots": outcomes(rnd["slots"], plain=True)}
    rnd["state"] = "waived"
    rnd.pop("context", None)
    return "all"


# ---- words -------------------------------------------------------------------------------------------------------

def outcomes(slots, plain=False):
    """"Codex passed; Claude Code stopped with an error (maybe refused by its provider)": each slot, plain words.
    plain: a skipped one says what it had done first ("couldn't run here, then skipped on your word")."""
    def said(x):
        w = x.get("outcome") or x.get("state")
        again = " (started again: it stopped before its findings)" if w == "running" and (x.get("tries") or 0) > 1 else ""
        was = f"{OUTCOME.get(x['was'], x['was'])}, then " if w == "waived" and x.get("was") and plain else ""
        return f"{cli(x.get('agent'))} {was}{OUTCOME.get(w, w)}{again}"
    return "; ".join(said(x) for x in slots if isinstance(x, dict))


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
        parts.append(f"{who} {'is' if one else 'are'} the person's: Herdr doesn't start {'it' if one else 'them'} again on "
                     "its own and no other reviewer stands in"
                     + (f"; it keeps {' and '.join(cli(x.get('agent')) + chr(39) + 's' for x in kept)} result" if kept else "")
                     + ". No round is used. " + ("" if running else
                     "Ask the person with your question tool, saying what failed, and offer two choices"
                     + ("" if one else ", for each reviewer") + ". Try again: once they say so, run "
                     f"{again[:-1]} --go-ahead \"<their own words{'' if one else ', naming the reviewer'}>\"` (only "
                     f"{'that reviewer starts' if one else 'the one they name starts'} again). Go on without it: once they "
                     f"say so, run {again[:-1]} --without \"<their own words{'' if one else ', naming the reviewer'}>\"`"
                     + (" (the round is decided by the others, and its merge waits for the person)." if kept or running
                        or len(rnd['slots']) > len(mine) else
                        " (no reviewer judged it: it is handed in without review, and the person merges it).")))
    return " ".join(parts)


def note(t):
    """The hand-in's line (card details, pull request): each reviewer's outcome on the newest round of this run, when
    it had several; else None."""
    from .commands import rounds_this_run
    rec = next((r for r in reversed(rounds_this_run(t)) if r.get("slots")), None)
    if not rec:
        return None
    line = f"Reviewers (round {rec.get('round')}, commit {str(rec.get('head') or '')[:7]}): {outcomes(rec['slots'], plain=True)}."
    waived = [x for x in rec["slots"] if x.get("waived")]
    if waived:
        line += (f" Skipped on the person's word: “{waived[0]['waived']}”; so its merge waits for the person.")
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
