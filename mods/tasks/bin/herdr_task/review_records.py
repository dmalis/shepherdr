"""The reviewer owns its verdict (dmalis/shepherdr#4, #255; fork/specs/reviewer-owns-verdict.md).

herdr-task starts a worktree task's reviewer itself, on one commit, with a prompt it writes and a launch id of its own,
and records the round from that reviewer's own session log: its words and its verdict line, on the commit it was
started on. So a round can't be misquoted (the worker's retelling), stale (recorded on a commit made after the review)
or lost (after a compaction the worker runs the same `reviewed` again: the launch row keeps the command, its prompt and
where it is). The worker runs one command before and after: `herdr-task reviewed <task>`.

Only tasks whose brief taught it (`t["review_records"]`, stamped when the brief is written), so a task already running
keeps its own words. ENABLED is the sync's switch for the whole patch; `tasks.review_records: false` in the settings
file (Everywhere or a repo) turns it off for new briefs.

One `reviewed` at a time per task list: each runs under the task list's lock (open_store), so two can't start two
reviewers or record one answer twice; what it runs there is bounded (hc run --bg, hc get, hc kill, one log read).

Nothing here types into a reviewer, answers its screens or starts another CLI after a failure (AGENTS.md "Nothing that
risks a ban"): it runs the brief's own Reviewer command with `hc run`, reads its local log, and ends it with `hc kill`
only once its answer is recorded.
"""

import json
import os
import secrets
import shlex
import subprocess

from .base import Fail, git, now, rest_record, run
from . import review_log

ENABLED = True
CONTEXT_MAX = 20000
BRIEF_MAX = 60000
EARLIER_MAX = 20000
HC_S = 30  # seconds an hc call may take here, under the task list's lock
# a reviewer at rest past its first turn whose log still has no finished answer: this long to write it, then failed
LOST_MS = 2 * 60 * 1000


def hc_json(*args):
    """base.hc_json bounded (HC_S): under the task list's lock nothing waits on hc for long. None when it fails."""
    try:
        r = run(["hc", *args, "--json"], timeout=HC_S)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return None
    return rest_record(d) if args[:1] == ("get",) else d


# ---- who it covers ----------------------------------------------------------------------------------------------

def setting_on(s, t):
    """tasks.review_records in the settings file for the task's space (Everywhere, then its repo), default on."""
    try:
        from .settings import settings_for
        v = (settings_for(s, t.get("space")).get("tasks") or {}).get("review_records")
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        v = None
    return v is not False


def on(t):
    """This task records its rounds from its reviewer's own log: its brief said so, and it works in a worktree."""
    return ENABLED and bool(t.get("review_records")) and t.get("mode") == "worktree"


# dmalis/shepherdr#5 (fork/specs/review-risk-final-check.md): the Settings block's Final check line, only when on
FINAL_WORDS = ("on: once your review rounds are used, `reviewed` has your last fix reviewed once more, only what changed "
               "since the last round; a must-fix there waits for the person")


def final_check(s, t, space=None):
    """(on, by): this task's Final check, where reviewer records cover it: its own --set final_check, else what its
    brief said (keep_review), else tasks.final_check in the settings file (Everywhere, then its repo). Default off."""
    covered = t.get("review_records") if "review_records" in t else setting_on(s, t)
    if not (ENABLED and t.get("mode") == "worktree" and covered):
        return False, None
    sets = t.get("set") or {}
    if "final_check" in sets:
        return sets["final_check"] == "on", "task"
    brief = t.get("brief_review")
    if isinstance(brief, dict) and "final_check" in brief:
        return bool(brief["final_check"]), brief.get("final_check_by")
    try:
        from .settings import by_layer, settings_for
        space = space or t.get("space")
        v = (settings_for(s, space).get("tasks") or {}).get("final_check") is True
        return v, by_layer(s, space, "tasks", "final_check", v, False)
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return False, None


def final_line(s, t, space=None):
    """(text, value, by) of the Settings block's Final check line, or None when off (no line: the brief as before)."""
    v, by = final_check(s, t, space)
    return (FINAL_WORDS, True, by) if v else None


def brief_words(s, t, ht, folder):
    """The brief's words for it, right after the closing line's review sentence, which they replace; stamps the task.
    "" (and unstamped) for a task it doesn't cover. Called each time a brief or a handoff is written."""
    if not (ENABLED and t.get("mode") == "worktree" and setting_on(s, t)):
        t.pop("review_records", None)
        return ""
    t["review_records"] = True
    try:
        rv = reviewer_row(s, t)
    except Exception:  # noqa: BLE001: no Reviewer line to keep; start() reads the settings then
        rv = None
    if rv:
        t["review_reviewer"] = {"agent": rv.get("agent"), "command": rv["command"]}   # the brief's, for every start
    cmd = f"{ht} reviewed {s.ref(t)} --folder {folder}"
    return (f" Herdr starts your reviewer, not you: this replaces the Review rule's `hc run` start, its prompt, its `hc read`, "
            f"and the `--report` and `--commit` above. Commit, run your checks that need a unix socket, then run `{cmd}` "
            f"(add `--context <a file>` with what those checks showed): Herdr starts your reviewer on your HEAD with the "
            f"brief's Reviewer command and writes its prompt (the brief, the diff by sha, the Must fix level, the last "
            f"round's findings). Wait for it with the `wait-for` it names, then run `{cmd}` again: Herdr records your "
            f"reviewer's own findings and verdict on the commit it read, ends it and shows them to you. Never start a "
            f"reviewer yourself or write its prompt. Ready refuses a commit your reviewer's verdict says must be fixed. A "
            f"finding you judge wrong: say why with `--report \"<why>\"` on your next reviewed (its reviewer reads it as your "
            f"words) and in your summary, or ask the person. Lost track (after a compaction)? Run `{cmd}` again: it says "
            f"where your reviewer is and what to do next, and starts it when none is running; `{ht} show {s.ref(t)} "
            f"--folder {folder}` prints its exact launch command. Never rebuild it from a summary or a log.")


def lost_words(s, t, ht, folder):
    """dmalis/shepherdr#255 (feedback a89512f623): for a brief that starts its reviewer itself, the one command that gives
    the exact Reviewer command back after a compaction (a summary keeps only a placeholder of it)."""
    return (f" Lost your reviewer's command (after a compaction)? `{ht} show {s.ref(t)} --folder {folder}` prints it "
            "exactly, on its Settings line Reviewer: copy it from there, never rebuild it from a summary or a log.")


# ---- the launch -------------------------------------------------------------------------------------------------

def launches(t):
    return [x for x in t.get("review_launches") or [] if isinstance(x, dict)]


def running(t):
    return next((x for x in reversed(launches(t)) if x.get("state") == "running"), None)


def records(t):
    """The rounds recorded from a reviewer's own log (a launch's), oldest first."""
    return [r for r in t.get("reviews") or [] if isinstance(r, dict) and r.get("launch")]


def reviewer_row(s, t):
    from .settings import task_settings
    row = next((x for x in task_settings(s, t) if x["label"] == "Reviewer"), None)
    value = (row or {}).get("value") or {}
    return value if value.get("command") else None


def expand(command, env=None):
    """The Reviewer line's command as argv, expanded as the worker's shell expands it when it runs it by hand: its
    `${TMPDIR:+…}` and `$PATH` in this (the worker's) environment, its quotes removed, no globbing. hc run starts a
    child in herdr-core's environment, so this must happen here. The command is the brief's own Settings line."""
    r = run(["sh", "-c", 'set -f; eval "set -- $1"; printf "%s\\0" "$@"', "sh", command], env=env, timeout=HC_S)
    if r.returncode != 0:
        raise Fail(f"Herdr couldn't read the Reviewer command ({(r.stderr or '').strip() or 'sh failed'}).")
    return r.stdout.split("\0")[:-1]


def fork_of(wt, base, sha):
    for b in (f"origin/{base}", base):
        ok, out, _ = git(wt, "merge-base", b, sha)
        if ok and out:
            return out
    return None


def must_words(s, t):
    from .settings import task_settings
    row = next((x for x in task_settings(s, t) if x["label"] == "Must fix"), None)
    return (row or {}).get("text") or "major and up (blocker, major)"


def cut(text, limit):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "\n(cut)"


def last_round(t, wt, sha):
    """The newest recorded round on an older commit of this branch (an ancestor of sha), else None."""
    return next((r for r in reversed(t.get("reviews") or []) if isinstance(r, dict) and r.get("head") and r["head"] != sha
                 and r.get("result") in ("report", "pass", "changes")
                 and git(wt, "merge-base", "--is-ancestor", r["head"], sha)[0]), None)


def prompt_for(s, t, wt, sha, launch, round_no, rounds, context=None, note=None):
    """The reviewer's prompt, written by Herdr: the launch line first (its log is found and checked by it), the brief
    word for word, what to read by sha, the Must fix level, the last round's own words and the verdict contract."""
    from .settings import TEMPLATES
    base = t.get("base") or "main"
    last = last_round(t, wt, sha)
    fork = fork_of(wt, base, sha)
    rng = f"{last['head']}..{sha}" if last else f"{fork}..{sha}" if fork else sha
    stat = git(wt, "diff", "--stat", rng)[1] if fork or last else ""
    parts = [f"Review {launch} of {s.name(t)} at commit {sha}.",
             f"You review this task's change with fresh eyes, read-only: round {round_no} of {rounds}. Your instructions are "
             f"in {os.path.join(TEMPLATES, 'reviewer.md')}: read them first. Must fix: {must_words(s, t)}.",
             "The brief, word for word:\n" + cut((t.get("prompt") or "").strip() or t.get("title") or "", BRIEF_MAX)]
    what = (f"What to review: commit {sha} in {wt}. Read it by its sha (`git -C {wt} show {sha}:<path>`), never the working "
            f"files: your worker may go on working there. To run a check on it, unpack that commit into a new folder of your "
            f"own temp folder first (`git -C {wt} archive {sha} | tar -x -C <it>`). ")
    if last:
        what += (f"A round was recorded on {last['head'][:12]}: review only what changed since, `git -C {wt} diff {rng}` (and "
                 "any merge's conflict resolutions), and check each of that round's findings: fixed, not fixed, or the fix "
                 "broke what it touches. Code that round passed isn't reviewed again.")
    else:
        what += f"The change is `git -C {wt} diff {rng}`, against {base}."
    parts.append(what + (f"\n{stat}" if stat else ""))
    if last and last.get("text"):
        who = "its reviewer's own words" if last.get("launch") else "as its worker recorded them"
        parts.append(f"That round's findings ({who}):\n" + cut(last["text"], EARLIER_MAX))
    disputed = next((r for r in reversed(records(t)) if r.get("head") == sha and r.get("verdict") == "must_fix"), None)
    if disputed and note:
        parts.append("A round on this same commit found what must be fixed, and your worker disputes it below: judge each "
                     "finding again, on the code. That round's findings (its reviewer's own words):\n"
                     + cut(disputed.get("text"), EARLIER_MAX))
    if note:
        parts.append("Your worker's own words on those findings (its reasons, not a reviewer's):\n" + cut(note, EARLIER_MAX))
    if context:
        parts.append("What your worker's own checks showed (your sandbox can't run those that need a unix socket):\n"
                     + cut(context, CONTEXT_MAX))
    parts.append("Your findings are your last message: must-fix apart from follow-up, each with its proof and its level. End "
                 "that message with one line of its own: the word Verdict and a colon, then must fix when any finding is at "
                 "or above the Must fix level, else nothing to fix. Herdr records that message as this round, word for word.")
    return "\n\n".join(parts)


def start(s, t, wt, sha, round_no, rounds, context=None, note=None):
    """Starts the reviewer on sha (the task's HEAD) as the worker's own child and keeps its launch row. Returns it."""
    # the Reviewer its brief gave (stamped by brief_words), so a later sign-in check never swaps its CLI
    rv = t.get("review_reviewer") or reviewer_row(s, t)
    if not rv:
        raise Fail(f"{s.name(t)} has no Reviewer command in its settings, so Herdr can't start its reviewer: ask the person "
                   "with your question tool.")
    base = t.get("base") or "main"
    if not last_round(t, wt, sha) and not fork_of(wt, base, sha):
        # every diff its reviewer reads has two commits, never the working files
        raise Fail(f"Herdr can't find {base} (this task's base branch) here, so it can't say what your change is: run "
                   f"`git -C {shlex.quote(wt)} fetch origin {base}`, then reviewed again. No reviewer started.")
    launch = "rv-" + secrets.token_hex(6)
    key = s.key(t)
    name = f"{s.ref(t).lower()}-review"   # as the brief names it (wait-for's HELPER), its label the task's key
    other = hc_json("get", name)
    if other and other.get("state") == "live":
        raise Fail(f"A reviewer named {name} is still running ({other.get('address')}), not one Herdr started for this round: "
                   f"wait for it to end, or end it (`hc kill {name}`), then run reviewed again. Herdr starts your reviewer itself.")
    agent = rv.get("agent") or "claude"
    prompt = prompt_for(s, t, wt, sha, launch, round_no, rounds, context, note)
    argv = expand(rv["command"])
    keep = None
    tmp = t.get("tmp")
    if tmp and os.path.isdir(tmp):
        keep = os.path.join(tmp, f"review-{launch}.md")
        try:
            with open(keep, "w") as f:
                f.write(prompt)
        except OSError:
            keep = None
    me = os.environ.get("HC_TERMINAL_ID")
    hc_argv = ["hc", "run", "--bg", "--json", "--name", name, "--cwd", wt, *(["--parent", me] if me else []),
               "--label", f"herdr.task={key}", "--label", "herdr.role=reviewer", "--label", f"herdr.agent={agent}",
               "--label", f"herdr.review={launch}", "--", *argv, prompt]
    try:
        r = run(hc_argv, timeout=HC_S)
    except subprocess.TimeoutExpired:
        raise Fail(f"hc run didn't answer in {HC_S} s, so Herdr doesn't know whether your reviewer started: run reviewed "
                   f"again (if {name} did start, it says so).")
    try:
        got = json.loads(r.stdout or "")
    except ValueError:
        got = None
    if r.returncode != 0 or not isinstance(got, dict) or not got.get("address"):
        said = (r.stderr or r.stdout or "").strip()
        from .machines import SANDBOX_WORDS
        if SANDBOX_WORDS.search(said):   # a Codex worker's sandbox: herdr-task's own commands run escalated (OWN)
            raise Fail("A sandbox keeps reviewed from reaching Herdr, so no reviewer started: run it again outside the "
                       "sandbox (Codex: with sandbox_permissions \"require_escalated\"; it runs without asking).")
        raise Fail(f"Herdr couldn't start your reviewer: {said[:300] or 'hc run failed'}. "
                   "It is no review round. Run reviewed again once; if it fails again, ask the person with your question tool.")
    row = {"id": launch, "sha": sha, "round": round_no, "agent": agent, "name": name, "address": got["address"], "at": now(),
           "state": "running", "command": rv["command"], "argv": argv, "prompt": keep, "cwd": wt,
           "hc": hc_argv[:-1]}   # #255: the whole launch but its prompt (that is its file)
    t.setdefault("review_launches", []).append(row)
    del t["review_launches"][:-20]
    s.dirty = True
    return row


def shown_command(row):
    """The launch as a command line, for show and for a worker that lost it (#255), its prompt by its file."""
    hc = row.get("hc") or ["hc", "run", "--bg", "--name", row.get("name") or "", "--cwd", row.get("cwd") or "",
                           "--label", "herdr.role=reviewer", "--label", f"herdr.review={row.get('id')}", "--",
                           *(row.get("argv") or [])]
    return shlex.join(hc) + " " + (f"\"$(cat {shlex.quote(row['prompt'])})\"" if row.get("prompt") else "<its prompt>")


# ---- the record -------------------------------------------------------------------------------------------------

def logs_of(s, t, row, k):
    """Where this launch's log may be, best first: its live process's own, the one found before, the one whose first
    message names its id. Each is checked by its own first message (answer_of), never taken on its place alone."""
    from .sessions import find_log, session_of
    pid = ((k or {}).get("foreground") or {}).get("pid")
    if pid:
        try:
            yield session_of(pid)[1]
        except Exception:  # noqa: BLE001: a process gone mid-read: the next place
            pass
    if row.get("log") and os.path.isfile(row["log"]):
        yield row["log"]
    a = {"agent": row.get("agent"), "at": row.get("at"), "ended": None}
    yield find_log(a, row["id"], [row.get("cwd"), t.get("worktree"), s.loc.get("folder")])


def answer_of(s, t, row, k):
    """(words, why, log): the first place whose log is this launch's (its first message names the launch id) and what
    it says. Another run's log (a foreground that changed, a stale path) never hides this launch's own."""
    why, seen = "no log", set()
    for log in logs_of(s, t, row, k):
        if not log or log in seen:
            continue
        seen.add(log)
        words, w = review_log.first_answer(log, row["id"])
        if w != "not this launch":
            return words, w, log
        why = w
    return None, why, None


def at_rest(k):
    """A live reviewer between turns (its answer given, nothing typed to it since): safe to end."""
    return bool(k) and k.get("state") == "live" and (k.get("status") or {}).get("state") in ("idle", "done")


def end(row, k):
    """Ends its reviewer once its round is saved, only at rest: one someone is talking to (a second turn) is left
    running (no agent's turn is ever interrupted). A failure here never loses the round."""
    if not (k and k.get("state") == "live"):
        return "gone"
    if not at_rest(k):
        row["left"] = True
        return "left"
    try:
        r = run(["hc", "kill", row["address"]], timeout=HC_S)
        return "ended" if r.returncode == 0 else "left"
    except (OSError, subprocess.SubprocessError):
        return "left"


def collect(s, t, row, note=None):
    """Reads the launch's reviewer: (record, None, its hc record) once its first turn's answer is in its log, or
    (None, why, k): "waiting" while there is none yet, else why there never will be (the launch failed). Its caller
    saves the round, then ends the reviewer (end)."""
    k = hc_json("get", row["address"])
    live = bool(k) and k.get("state") == "live"
    error = ((k or {}).get("status") or {}).get("state") == "error"
    if live and not (k.get("turn") or 0) and not error:
        return None, "waiting", k   # before the end of its first turn: starting, a start screen, or at work
    words, why, log = answer_of(s, t, row, k)
    if log and row.get("log") != log:
        row["log"] = log
        s.dirty = True
    if words is None:
        if live and not error and why in ("no answer yet", "no log"):
            if not at_rest(k):
                row.pop("quiet_since", None)
                return None, "waiting", k   # at work (or someone typed to it): its log says when its answer ended
            # at rest past its first turn and its log still has no finished answer: a moment to write it, then failed
            since = row.setdefault("quiet_since", now())
            s.dirty = True
            if now() - since < LOST_MS:
                return None, "waiting", k
        row["state"], row["why"] = "failed", why
        s.dirty = True
        if live and (at_rest(k) or error):
            end(row, k)   # no round of its own; one at work on a turn someone typed is left alone
        return None, why, k
    rec = {"round": None, "result": "report", "text": review_log.kept(words), "head": row["sha"], "launch": row["id"],
           "verdict": review_log.verdict(words), "log": log, "at": now(), "by": row.get("address"),
           **({"note": " ".join(str(note).split())[:2000]} if note else {})}
    row["state"] = "recorded"
    s.dirty = True
    return rec, None, k


def verdict_word(rec):
    return {"must_fix": "must fix", "clear": "nothing to fix"}.get(rec.get("verdict"), "none (it gave no Verdict line)")


WHY = {"cut off": "its turn was cut off", "an error": "it ended in an error", "no words": "it ended with no words",
       "not this launch": "its log is another run's", "no log": "Herdr found no log of it",
       "no answer yet": "it ended before its answer"}


# ---- reviewed ---------------------------------------------------------------------------------------------------

def cmd_reviewed(args):
    """`reviewed` for a task this covers: starts its reviewer, says it is still at work, or records its answer. Returns
    False (nothing done) for any other task, which then records as before."""
    if getattr(args, "proof", None):
        return False   # dmalis/shepherdr#423: an artifact's round keeps its own path
    from . import commands as c  # its open_store, view and say, as the commands use them (and tests stand in for)
    from .launch import own_path
    from .commands import (STATUSES, newer_words, rounds_this_run, rounds_used, work_tree,
                           work_words)
    with c.open_store(args) as s:
        t = s.find(args.id)
        if not on(t):
            return False
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}).")
        review, rounds = c.review_limits(s, t)
        if not review:
            raise Fail(f"Review is off for {s.name(t)}: there is no round to record.")
        ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
        again = f"`{ht} reviewed {ref} --folder {folder}`"
        if getattr(args, "commit", None):
            raise Fail(f"Herdr records each round on the commit it started your reviewer on, so --commit isn't needed: run "
                       f"{again}.")
        where, branch = work_tree(s, t, getattr(args, "folder", None))
        wt = t.get("worktree")
        from .research_review import round_on
        if not running(t) and round_on(s, t, wt, args, where) is not None:
            return False   # dmalis/shepherdr#423, #464: no commit of its own (a research task): its artifact's round, as before
        head = git(where, "rev-parse", branch)[1] if where else None
        if not where or not head or not wt or not os.path.isdir(wt):
            raise Fail(f"{s.name(t)}'s worktree isn't here, so there is no commit to review.")
        used = rounds_used(t)
        out = {"round": used, "rounds": rounds}
        row = running(t)
        if row:
            rec, why, k = collect(s, t, row, getattr(args, "report", None))
            if rec:
                rec["round"] = used + 1
                t.setdefault("reviews", []).append(rec)
                t.pop("review_out", None)
                if hasattr(s, "save"):
                    s.save()   # the round is kept before anything else can fail (its reviewer ended or not)
                ended = end(row, k)
                how = {"ended": f"{row.get('name')} ended", "gone": f"{row.get('name')} had ended",
                       "left": f"{row.get('name')} left running: it is at work on a later turn, so it wasn't interrupted; "
                               f"end it once it rests (`hc kill {row.get('name')}`)"}[ended]
                text = (f"{s.name(t)}: review round {used + 1} of {rounds} recorded for commit {rec['head'][:7]}, from your "
                        f"reviewer's own log ({how}). Its verdict: {verdict_word(rec)}."
                        + newer_words(where, branch, rec["head"], rounds - used - 1)
                        + f"\n\nIts own words, as recorded:\n{rec['text']}")
                out.update(round=used + 1, recorded=True, verdict=rec.get("verdict"), head=rec["head"])
            elif why == "waiting":
                name = row.get("name") or row.get("address")
                text = (f"{s.name(t)}: your reviewer {name} hasn't finished its first answer yet (commit {row['sha'][:7]}): "
                        f"no round yet. Wait for it with `{ht} wait-for {name} --timeout 600`, then run {again} again. If it "
                        "waits on a start screen (trust, hooks, imports or sign-in), that screen is the person's to answer: "
                        "tell them \"Your reviewer is waiting on a startup screen; answer it in its terminal\", and never "
                        "press keys in it yourself.")
                if row.get("quiet_since"):
                    # at rest past its first turn, no finished answer in its log yet: bounded, never forever
                    left = max(0, (row["quiet_since"] + LOST_MS - now()) // 1000)
                    text = (f"{s.name(t)}: your reviewer {name} is at rest, but its log has no finished answer yet (commit "
                            f"{row['sha'][:7]}): no round yet. Run {again} again in {left} s or more: if there still is none "
                            "then, Herdr marks it failed (no round used) and the next reviewed starts it once more.")
                out.update(waiting=row.get("name"))
            else:
                text = (f"{s.name(t)}: your reviewer {row.get('name')} (commit {row['sha'][:7]}) ended without its findings: "
                        f"{WHY.get(why, why)}. It is no review round. Run {again} to start it once more; if that one fails "
                        "too, ask the person with your question tool, saying what failed.")
                out.update(failed=why)
            v = c.view(s, t)
        else:
            if git(where, "status", "--porcelain", "--untracked-files=no")[1]:
                raise Fail(f"{where} has uncommitted changes: commit them first, so your reviewer reviews a commit "
                           f"({head[:7]} is your HEAD now).")
            done = next((r for r in reversed(records(t)) if r.get("head") == head), None)
            heads = {r.get("head") for r in rounds_this_run(t) if r.get("head") and r.get("verdict") != "must_fix"}
            # a must-fix verdict its worker disputes (--report: why) may be reviewed again, with those reasons, on a round
            disputed = done and done.get("verdict") == "must_fix" and getattr(args, "report", None)
            if done and not disputed:
                text = (f"{s.name(t)}: your reviewer already reviewed commit {head[:7]} (round {done.get('round')}); its "
                        f"verdict: {verdict_word(done)}. Fix what must be fixed and commit (a new commit gets a new round "
                        "while rounds are left), or say ready. A must-fix finding you judge wrong: run reviewed with "
                        "`--report \"<why>\"` to have it reviewed again with your reasons (it uses a round).")
                out.update(already=head)
            elif head not in heads and heads and c.carried_over(s, t, wt, heads, head):
                text = (f"{s.name(t)}: commit {head[:7]} only adds the base branch to a reviewed commit: its review holds, no "
                        "round used. Say ready.")
                out.update(carried=True)
            elif used >= rounds:
                raise Fail(f"All {rounds} review rounds of {s.name(t)} are used: that is the number the person asked for, so "
                           "no more review. Fix what the last round found at or above Must fix, commit, and say ready, writing "
                           "on the card (its details) that the last fix wasn't reviewed again.")
            else:
                context = None
                if getattr(args, "context", None):
                    try:
                        with open(args.context, errors="replace") as f:
                            context = f.read(CONTEXT_MAX + 1)
                    except OSError as e:
                        raise Fail(f"Herdr couldn't read --context {args.context}: {e.strerror or e}.")
                row = start(s, t, wt, head, used + 1, rounds, context, getattr(args, "report", None))
                text = (f"{s.name(t)}: started your reviewer {row['name']} on commit {head[:7]} (round {used + 1} of {rounds}, "
                        f"not recorded yet). Wait for it with `{ht} wait-for {row['name']} --timeout 600`, then run {again} "
                        "again: Herdr records its own findings.")
                out.update(started=row["name"], launch=row["id"], head=head)
            v = c.view(s, t)
    c.say(args, {**v, **out}, text)
    return True


# ---- ready, show, review-more -----------------------------------------------------------------------------------

def refusal(s, t, wt, base_refusal, carried):
    """Ready's review check for a task this covers: a must-fix verdict of its reviewer on the final commit (or on a
    commit that carries over to it) refuses whatever rounds are left; else Shepherdr's own check (base_refusal), in
    words that say Herdr starts the reviewer."""
    head = t.get("head")
    from .launch import own_path
    ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
    again = f"`{ht} reviewed {ref} --folder {folder}`"
    from . import commands as c
    if not c.review_limits(s, t)[0]:
        return base_refusal(s, t, wt)   # Review off (the person's way out): no verdict holds ready, as Shepherdr's own
    if t.get("review_gate") and head and wt and os.path.isdir(wt):
        for r in reversed(records(t)):
            # the same reviewed work at its new commit after Herdr's own rebase (stack.move) keeps its verdict
            mine = {r.get("head")} | c.moved_reviewed(t, {r.get("head")})
            if head in mine or carried(s, t, wt, {r.get("head")}, head):
                if r.get("verdict") == "must_fix":
                    return (f"Your reviewer found what must be fixed on {r['head'][:7]} (its verdict: must fix), so ready "
                            f"doesn't take that commit. Fix it and commit, then run {again} while rounds are left (all used: "
                            "say ready, and write in --details that the fix wasn't reviewed again). A finding you judge "
                            f"wrong: while rounds are left, run {again[:-1]} --report \"<why>\"` to have it reviewed again "
                            "with your reasons; else ask the person with your question tool (only they add a round).")
                break
    why = base_refusal(s, t, wt)
    if not why:
        return None
    row = running(t)
    if row:
        return (f"Review is on and your final commit {(head or '')[:7]} has no round recorded yet. Your reviewer "
                f"{row.get('name')} was started on {row['sha'][:7]}: wait for it (`{ht} wait-for {row.get('name')} --timeout "
                f"600`), then run {again} to record its findings, then ready again.")
    from .commands import review_limits, rounds_used
    rounds = review_limits(s, t)[1]
    return (f"Review is on and your final commit {(head or '')[:7]} isn't reviewed. Run {again}: Herdr starts your reviewer "
            f"on it; wait for it, then run reviewed again to record its findings, then ready. {rounds - rounds_used(t)} of "
            f"{rounds} rounds left.")


def more_words(s, t, rounds):
    """What review-more tells a task this covers (its agent runs reviewed, never starts a reviewer itself)."""
    from .launch import own_path
    return (f"Your Assistant added one review round to {s.name(t)}: {rounds + 1} in all. Run `{own_path()} reviewed "
            f"{s.ref(t)} --folder {shlex.quote(s.loc['folder'])}`: Herdr starts your reviewer on your final commit (what "
            "changed since the last reviewed commit, with that round's findings); wait for it, run reviewed again to record "
            "its findings, then run ready again.")


def show_lines(t):
    """What `herdr-task show` adds: the newest launch (#255) and the newest record's commit and verdict."""
    out = []
    row = (launches(t) or [None])[-1]
    if row:
        out.append(f"reviewer launch {row.get('id')} ({row.get('state')}" + (f": {WHY.get(row['why'], row['why'])}" if row.get("why")
                   else "") + f"): {row.get('name')} on commit {(row.get('sha') or '')[:7]}, started as: {shown_command(row)}")
    rec = (records(t) or [None])[-1]
    if rec:
        out.append(f"reviewer's own record ({(rec.get('head') or '')[:7]}): verdict {verdict_word(rec)}")
    return out
