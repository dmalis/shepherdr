"""Later review rounds continue the reviewer (dmalis/shepherdr#1149, docs/specs/review-continue.md).

The one owner of whether a review round resumes the session of the reviewer that gave the round before, or starts a fresh
reviewer: the switch (tasks.review_continue, on by default, Everywhere or a repo), the session it would resume, the
arguments that resume it, the prompt words it is handed, and the words the record and `show` say it in. review_records
asks it at each start; nothing else decides.

Round 1, the final check and a design round are always fresh. A round that can't continue (its last session's log is
gone, another kind of reviewer, no log at all, its terminal still running, a dispute re-judged on the same commit) starts
fresh and its record says why (`fresh_why`), never silently."""

import os
import re

SETTING = "tasks.review_continue"
LABEL = "Later review rounds"
DEFAULT = True

ANSWER_MAX = 20000   # a worker's answer handed whole in a continued prompt; a longer one goes in a fresh round's file

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
CLI = {"codex": "Codex", "claude": "Claude Code"}

# the prompt's words for a continued round (review_records.prompt_for puts them where a fresh round's own sit)
SAME = ("You are the same reviewer that gave round {n}: Herdr resumed your own session, so the code you read, your "
        "instructions and your findings are already in your context. Your instructions are the same (read the file again "
        "only if you no longer have them).")
OWN = "Your own findings in round {n}, on commit {head}, verdict: {verdict}:\n{text}"
ANSWER = "Your worker's own words on them (what it changed, or why not):\n{text}"
ASK = ("Do this, in order: first, for each finding of yours above say whether it is fixed now, with the line of the new "
       "code that shows it (or not fixed, or the fix broke something); then review the change since, which is the only "
       "new code, for new problems. Code you already passed isn't read again unless this change touches it.")


def on(s, t):
    """Later review rounds for t's repo (its own value, then Everywhere's): True (on unless set off), False, or None when
    the settings module can't confirm the value (a lost or unreadable file): plan then starts fresh and says so. Read now,
    at each round, never kept from a brief."""
    try:
        from . import effective_settings as E
        got = E.effective(E.read(), E.Repo(s.loc["folder"], t.get("space")), SETTING)
    except Exception:  # noqa: BLE001
        return None
    return None if got.source == "unreadable" else got.value is not False


def session_of_log(log):
    """(kind, session id) of a reviewer's log by its file name, else (None, None): Codex's rollout-<time>-<uuid>.jsonl,
    Claude Code's <uuid>.jsonl."""
    name = os.path.basename(str(log or ""))
    m = re.fullmatch(rf"rollout-.*?({UUID})\.jsonl", name)
    if m:
        return "codex", m.group(1)
    m = re.fullmatch(rf"({UUID})\.jsonl", name)
    return ("claude", m.group(1)) if m else (None, None)


def previous(last, agent):
    """(its slot or record, its findings) of the reviewer `agent` in the recorded round `last`: the slot it judged when
    the round had several reviewers, else the record itself."""
    slots = [x for x in last.get("slots") or [] if isinstance(x, dict)]
    if slots:
        # the round is one this reviewer judged (review_slots.judged_last chose it): its slot that kept findings
        mine = next((x for x in reversed(slots) if x.get("agent") == agent and x.get("findings")), None)
        return mine, (mine or {}).get("findings")
    return last, last.get("text")


def plan(s, t, last, sha, agent, final=False, design=False, note=None, answer=None, alive=None):
    """What this start does about continuing, or None when the switch has nothing to say here (off, round 1, the final
    check, a design round): {"fresh": why} when it is on and the round starts fresh anyway, else {"session", "kind", "log",
    "round", "head", "findings", "verdict"} for the session to resume. last: the recorded round this reviewer reads on from
    (review_records.last_round, or review_slots.judged_last for one of several); agent: this reviewer's CLI; alive: whether
    a terminal is still open on a launch id (tests pass it; the default asks herdr-core)."""
    if design or final or not last:
        return None
    switch = on(s, t)
    if switch is None:   # a switch the person may have set to Fresh reviewer: never guessed on
        return {"fresh": "Herdr couldn't read the settings to confirm Later review rounds is on"}
    if not switch:
        return None
    if note or last.get("head") == sha:
        return {"fresh": "it judges a dispute of the last round again, on the same commit"}
    if answer and len(answer) > ANSWER_MAX:
        return {"fresh": "its worker's answer is too long to hand over in a resumed session"}
    mine, findings = previous(last, agent)
    if not mine:
        return {"fresh": f"{CLI.get(agent, 'this reviewer')} gave no judged findings in round {last.get('round') or 'before'}"}
    log = mine.get("log")
    if not log:
        return {"fresh": f"round {last.get('round') or 'before'} was recorded without a reviewer's log"}
    kind, sid = session_of_log(log)
    if not sid:
        return {"fresh": "its last session's log has no session id Herdr can read"}
    if kind != agent:
        return {"fresh": f"round {last.get('round')} was {CLI.get(kind, 'another reviewer')}'s, not {CLI.get(agent, agent)}'s"}
    if not os.path.isfile(log):
        return {"fresh": "its last session's log is no longer on this machine"}
    if sid in (t.get("review_unresumable") or []):
        return {"fresh": "the reviewer's CLI wouldn't resume its last session"}
    from .provider import provider_cut
    from .tick import cut_stop
    from . import provider_stop
    cut = provider_cut(log)
    stop = cut_stop(cut) if cut else None
    if stop and provider_stop.restricted(*stop):   # the same stops that hold a worker's start (launch_gate.own_stop)
        return {"fresh": "its last reviewer's session ended on its provider's stop, so it isn't resumed"}
    launch = mine.get("launch") or last.get("launch")
    if launch and (alive or still_open)(launch):
        return {"fresh": "its last reviewer's terminal is still open"}
    return {"session": sid, "kind": kind, "log": log, "round": last.get("round"), "head": last.get("head"),
            "findings": findings, "verdict": last.get("verdict") if not last.get("slots") else mine.get("verdict")}


def still_open(launch):
    """Whether herdr-core has a live terminal for the reviewer launch id."""
    from .review_records import hc_json
    got = hc_json("ls", "--label", f"shepherdr.review={launch}")
    return isinstance(got, dict) and any(x.get("state") == "live" for x in got.get("terminals") or [])


def resume_args(kind, sid):
    """The arguments that follow a reviewer's own command line (and come before its prompt) to resume session sid.
    Codex: `codex <its flags> resume <id> <prompt>`; Claude Code: `claude <its flags> --resume=<id> <prompt>`, as one word,
    so its optional value never takes the prompt."""
    return ["resume", sid] if kind == "codex" else [f"--resume={sid}"]


def row_note(c):
    """What the launch row (and so the record) keeps of a plan: {"continued": …} or {"fresh_why": …}, or {}."""
    if not c:
        return {}
    if c.get("fresh"):
        return {"fresh_why": c["fresh"]}
    return {"continued": {"from_round": c.get("round"), "head": str(c.get("head") or "")[:12], "session": c["session"],
                          "kind": c["kind"], "log": c.get("log")}}


def own_words(c, answer=None):
    """The prompt's block of the reviewer's own last findings (and its worker's answer to them)."""
    verdicts = {"must_fix": "must fix", "clear": "nothing to fix", "passed": "nothing to fix"}
    text = OWN.format(n=c.get("round") or "before", head=str(c.get("head") or "")[:12],
                      verdict=verdicts.get(c.get("verdict"), "none given"), text=c.get("findings") or "(none recorded)")
    return text + ("\n\n" + ANSWER.format(text=answer) if answer else "")


def words(rec):
    """Plain words for what a recorded round says of continuing, "" when it says nothing (the switch had nothing to say
    about it): one clause per reviewer when the round had several. The record keeps them as `continued_words`, for the
    task's card to show as they are."""
    parts = [x for x in (rec.get("slots") or []) if isinstance(x, dict)] or [rec]
    out = []
    for x in parts:
        who = f"{CLI.get(x.get('agent'), 'the reviewer')}: " if rec.get("slots") else ""
        c = x.get("continued")
        if isinstance(c, dict):
            out.append(f"{who}continued round {c.get('from_round') or 'before'}'s reviewer (session {str(c.get('session') or '')[:8]})")
        elif x.get("fresh_why"):
            out.append(f"{who}started a fresh reviewer: {x['fresh_why']}")
    return "; ".join(out)
