"""The reviewer owns its verdict (dmalis/shepherdr#4, #255; docs/specs/reviewer-owns-verdict.md).

shepherdr-task starts a worktree task's reviewer itself, on one commit, with a prompt it writes and a launch id of its own,
and records the round from that reviewer's own session log: its words and its verdict line, on the commit it was
started on. So a round can't be misquoted (the worker's retelling), stale (recorded on a commit made after the review)
or lost (after a compaction the worker runs the same `reviewed` again: the launch row keeps the command, its prompt and
where it is). The worker runs one command before and after: `shepherdr-task reviewed <task>`.

Only tasks whose brief taught it (`t["review_records"]`, stamped when the brief is written), so a task already running
keeps its own words. ENABLED is the sync's switch for the whole patch; `tasks.review_records: false` in the settings
file (Everywhere or a repo) turns it off for new briefs.

One `reviewed` at a time per task list: each runs under the task list's lock (open_store), so two can't start two
reviewers or record one answer twice; what it runs there is bounded (hc run --bg, hc get, hc kill, one log read).

Nothing here types into a reviewer, answers its screens or starts another CLI after a failure (AGENTS.md "Nothing that
risks a ban"): it runs the brief's own Reviewer command with `hc run`, reads its local log, and ends it with `hc kill`
only once its answer is recorded.
"""

import argparse
import json
import os
import secrets
import shlex
import subprocess

from .base import Fail, git, now, rest_record, run
from . import review_continue, review_log
from .ask_closed import notice
from .wait_words import wait_line  # #584: the one wait, in the same words everywhere
from .store import open_store
from .output import say, view
from .settings import review_limits
from . import review_slots, landing, review_ledger, review_design, review_decide, answer_first

ENABLED = True
CONTEXT_MAX = 20000
BRIEF_MAX = 60000
EARLIER_MAX = 20000
HC_S = 30  # seconds an hc call may take here, under the task list's lock
# a reviewer at rest past its first turn whose log still has no finished answer: this long to write it, then failed
LOST_MS = 2 * 60 * 1000


class Unsure(Fail):
    """`hc run` may have started the reviewer, but didn't say so (a timeout, or no answer to read): with several
    reviewers its slot is the person's at once, "didn't confirm its start", and never started again on its own
    (review_slots.launch)."""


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


# dmalis/shepherdr#5 (docs/specs/review-risk-final-check.md): the Settings block's Final check line, only when on
# #558: a must-fix there has its fix checked once more, on its own; only after that does the task wait
FINAL_WORDS = ("on: once your review rounds are used, `reviewed` has your last fix reviewed once more, only what changed "
               "since the last round; a must-fix there has its fix checked once more the same way (at most two final "
               "checks), and only a must-fix in the second waits for whoever decides")


def final_check(s, t, space=None):
    """(on, by): this task's Final check, where reviewer records cover it: its own --set final_check, else what its
    brief said (keep_review), else tasks.final_check in the settings file (Everywhere, then its repo). Default off."""
    covered = t.get("review_records") if "review_records" in t else setting_on(s, t)
    if not (ENABLED and t.get("mode") == "worktree" and covered):
        return False, None
    from .landing import covers
    if covers(t):
        return False, None   # dmalis/shepherdr#730: gone for tasks started since; landing.py decides what isn't green
    sets = t.get("set") or {}
    if "final_check" in sets:
        return sets["final_check"] == "on", "task"
    brief = t.get("brief_review")
    if isinstance(brief, dict) and "final_check" in brief:
        return bool(brief["final_check"]), brief.get("final_check_by")
    kept = t.get("brief_final_check")
    if isinstance(kept, dict):
        return bool(kept.get("on")), kept.get("by")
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
    "" (and unstamped) for a task it doesn't cover. Called each time a brief or a handoff is written. Several reviewers
    (3.2.26's reviewer.agents) are each started and recorded on their own (review_slots.py, dmalis/shepherdr#730)."""
    if not (ENABLED and t.get("mode") == "worktree" and setting_on(s, t)):
        t.pop("review_records", None)
        t.pop("review_reviewers", None)
        return ""
    review_slots.stamp(s, t)   # #730: several reviewers, one slot each, fixed with the brief
    t["review_records"] = True
    if landing.covers(t):
        landing.stamp(t, fresh=True)   # dmalis/shepherdr#730: a handoff with no brief before it lands by the new policy
    elif "final_check" not in (t.get("brief_review") if isinstance(t.get("brief_review"), dict) else {}) and "brief_final_check" not in t:
        # #5: a handoff (no keep_review) keeps what its words promise, as a brief does (keep_review)
        on, by = final_check(s, t)
        t["brief_final_check"] = {"on": on, **({"by": by} if on else {})}
    try:
        rv = reviewer_row(s, t)
    except Exception:  # noqa: BLE001: no Reviewer line to keep; start() reads the settings then
        rv = None
    if rv:
        t["review_reviewer"] = {"agent": rv.get("agent"), "command": rv["command"]}   # the brief's, for every start
    cmd = f"{ht} reviewed {s.ref(t)} --folder {folder}"
    from .review_proof import brief_step   # dmalis/shepherdr#678: its proof before its round, for its reviewer's packet
    return (f" Herdr starts your reviewer, not you: this replaces the Review rule's `hc run` start, its prompt, its `hc read`, "
            f"and the `--report` and `--commit` above. Commit, run your checks that need a unix socket"
            f"{brief_step(s, t)}, then run `{cmd}` "
            f"(add `--context <a file>` with what those checks showed): Herdr starts your reviewer on your HEAD with the "
            f"brief's Reviewer command and writes its prompt (the brief, the diff by sha, the Must fix level, the last "
            f"round's findings). Wait for it with the `wait-for` it names, then run `{cmd}` again: Herdr records your "
            f"reviewer's own findings and verdict on the commit it read, ends it and shows them to you. Never start a "
            f"reviewer yourself or write its prompt. Ready refuses a commit your reviewer's verdict says must be fixed. A "
            f"finding you judge wrong: say why with `--report \"<why>\"` on your next reviewed (its reviewer reads it as your "
            f"words) and in your summary, or ask the person. Lost track (after a compaction)? Run `{cmd}` again: it says "
            f"where your reviewer is and what to do next, and starts it when none is running; `{ht} show {s.ref(t)} "
            f"--folder {folder}` prints its exact launch command. Never rebuild it from a summary or a log."
            # #543: the issues and description it checks; feedback c9ffcc8272: a design round before building
            f" Herdr hands your reviewer the issues your brief names and your planned pull request description (add "
            f"`--pr-body \"<it>\"` to reviewed), as its sandbox can't reach GitHub. A design review before you build (when "
            f"your brief asks for one): write the design in a file and run `{cmd} --design <the file>`; Herdr starts your "
            f"reviewer on it the same way, as a design round that uses none of your review rounds; wait for it, then run "
            f"the same command again to record its verdict."
            # #266: the risk line its reviewer ends with; dmalis/shepherdr#730: the person's Ask me first list instead;
            # #801: nothing on it (Ban risk off, no items of the person's), no line is asked for (line_asked): no words
            + ((" Your reviewer also says which items of the person's Ask me first list your change touches (its Ask me "
                "first line): one named, or no line, keeps it from merging on its own, and the person merges it from its "
                "card." if landing.items_all(s, t) else "") if landing.covers(t) else
               " Your reviewer also says whether your change is risky to merge unseen (its Risky change line): a yes, or "
               "none, keeps it from merging on its own, and the person merges it from its card.")
            # #5: one more round of the last fix, which replaces "say ready without another round" above
            + (f" Final check is on: this replaces \"once all rounds are used, say ready without another round\" above. "
               f"Once they are used, commit your last fix and run `{cmd}` once more: Herdr has it reviewed one final time "
               "(only what changed since the last round). If that finds what must be fixed, fix it, commit and run "
               f"`{cmd}` again: Herdr checks your fix once more the same way (at most two final checks). If the second "
               "still finds what must be fixed, fix it, commit, set your status line to \"Final check found a must-fix\" "
               "and end your turn: Herdr hands the findings to whoever decides for the task, and their answer comes to "
               "you. Never ask for a review round yourself."
               if final_check(s, t)[0] else "")
            + review_slots.brief_words(t))   # #730: several reviewers, each on its own


def lost_words(s, t, ht, folder):
    """dmalis/shepherdr#255 (feedback a89512f623): for a brief that starts its reviewer itself, the one command that gives
    the exact Reviewer command back after a compaction (a summary keeps only a placeholder of it)."""
    return (f" Lost your reviewer's command (after a compaction)? `{ht} show {s.ref(t)} --folder {folder}` prints it "
            "exactly, on its Settings line Reviewer: copy it from there, never rebuild it from a summary or a log.")


# ---- the launch -------------------------------------------------------------------------------------------------

def launches(t):
    return [x for x in t.get("review_launches") or [] if isinstance(x, dict)]


def running(t, design=False):
    """The launch still running: a code round's, or (design) a design round's (review_design.py)."""
    return next((x for x in reversed(launches(t)) if x.get("state") == "running" and bool(x.get("design")) == design), None)


def running_all(t, design=False):
    """Every launch still running, oldest first: one, or a round's several reviewers (review_slots.py, #730)."""
    return [x for x in launches(t) if x.get("state") == "running" and bool(x.get("design")) == design]


def records(t):
    """The rounds recorded from a reviewer's own log (a launch's), oldest first."""
    return [r for r in t.get("reviews") or [] if isinstance(r, dict) and r.get("launch")]


def passed_for(s, t, wt, head, carried=None):
    """A round of this run (the final check's too) whose verdict isn't must fix speaks for head: on it, on a commit
    Herdr's own restack made it from (moved_reviewed), or one that carries over to it (carried: review_ledger.carried_over).
    One answer for reviewed and ready, so neither asks for a round the other refuses (#5). A must-fix the deciding side
    moved to a follow-up on head (#558, review_decide) passes too."""
    from .review_decide import covers
    if covers(s, t, wt, head, carried):
        return True
    # a final check passes only on its own clear verdict (none given is no pass: the person reads it); dmalis/shepherdr#730:
    # a round with a reviewer skipped on the person's word is no pass either (ready takes it only by their word: refusal)
    # layer 8 review round 1 (#832): a round from a reviewer's own log with no verdict line passes nothing either (the
    # ledger's no_verdict): When review isn't fully green holds it, never Merge on its own
    heads = {r.get("head") for r in review_ledger.rounds_this_run(t) if r.get("head") and r.get("verdict") != "must_fix"
             and not (r.get("final") and r.get("verdict") != "clear") and not r.get("waived")
             and not (r.get("launch") and not r.get("verdict"))}
    if not heads or not head:
        return False
    if head in heads or head in review_ledger.moved_reviewed(t, heads):
        return True
    return bool(wt) and os.path.isdir(wt) and bool((carried or review_ledger.carried_over)(s, t, wt, heads, head))


def finals(t):
    """The final check's records (#5): at most review_decide.FINAL_MAX, ever (#558; as rounds_used counts every round,
    not this run's)."""
    return [r for r in records(t) if r.get("final")]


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
    """Where sha parted from its base: the newer of the remote's and the local base's merge-bases (#578)."""
    from .review_since import fork
    return fork(wt, base, sha)


def must_words(s, t):
    from .settings import task_settings
    row = next((x for x in task_settings(s, t) if x["label"] == "Must fix"), None)
    return (row or {}).get("text") or "major and up (blocker, major)"


def cut(text, limit):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "\n(cut)"


def last_round(t, wt, sha, final=False):
    """The newest recorded round on another commit that is still here, else None: an older commit of this branch, or
    (#5, #578) one an amend or a rebase rewrote since, as a later round reads only the task's own change since it
    (review_since). final is kept for its callers; every round reads it the same way now."""
    return next((r for r in reversed(t.get("reviews") or []) if isinstance(r, dict) and r.get("head") and r["head"] != sha
                 and r.get("result") in ("report", "pass", "changes")
                 and git(wt, "cat-file", "-e", r["head"] + "^{commit}")[0]), None)


def earlier_rounds(t, sha):
    """This run's recorded rounds before the one starting on sha (#578), oldest first: every one but a round on sha
    that passed (a must-fix on sha is the dispute its worker answers)."""
    from .review_ledger import rounds_this_run
    return [r for r in rounds_this_run(t) if r.get("head") and (r["head"] != sha or r.get("verdict") == "must_fix")]


def prompt_for(s, t, wt, sha, launch, round_no, rounds, context=None, note=None, final=False, issues=None, answer=None,
               last="round", cont=None):
    """The reviewer's prompt, written by Herdr: the launch line first (its log is found and checked by it), the brief
    word for word, what to read by sha (a later round: only the task's own change since the last round, #578), the
    Must fix level, every earlier round's own words with its worker's answer to them, and the verdict contract (its
    risk line, then its verdict line). last: the round this reviewer reads on from, when not the newest (#730: one
    of several reads on from the last commit it judged itself, review_slots.judged_last; None: the whole change).
    cont (dmalis/shepherdr#1149, review_continue.plan): the session this round resumes: the prompt then speaks to that
    same reviewer, with its own last findings in place of every earlier round's."""
    from .settings import template_file
    from . import review_since
    base = t.get("base") or "main"
    last = last_round(t, wt, sha, final) if last == "round" else last
    fork = fork_of(wt, base, sha)
    from .review_decide import finals_used, nth
    which = (f"the final check ({nth(finals_used(t) + 1)}): one more round after all {rounds}, of the last fix only "
             "(dmalis/shepherdr#5)" if final else f"round {round_no} of {rounds}")
    if cont:   # dmalis/shepherdr#1149: the same reviewer, resumed
        you = (f"You continue your review of this task's change, read-only: {which}. "
               + review_continue.SAME.format(n=cont.get("round") or "before"))
    else:
        you = (f"You review this task's change with fresh eyes, read-only: {which}. Your instructions are "
               f"in {template_file('reviewer')}: read them first.")
    parts = [f"Review {launch} of {s.name(t)} at commit {sha}.",
             f"{you} Must fix: {must_words(s, t)}.",
             "The brief, word for word:\n" + cut((t.get("prompt") or "").strip() or t.get("title") or "", BRIEF_MAX)]
    what = (f"What to review: commit {sha} in {wt}. Read it by its sha (`git -C {wt} show {sha}:<path>`), never the working "
            f"files: your worker may go on working there. To run a check on it, unpack that commit into a new folder of your "
            f"own temp folder first (`git -C {wt} archive {sha} | tar -x -C <it>`). ")
    if last:
        name = "the final check" if last.get("final") else f"round {last['round']}" if last.get("round") else "a round"
        words, sides = review_since.what_words(wt, base, last["head"], sha, name)
        what += words
    elif fork:
        sides = (f"{fork}..{sha}",)
        what += f"The change is `git -C {wt} diff {fork}..{sha}`, against {base}." + review_since.first_words(wt, fork, sha)
    else:
        sides = ()
        what += f"The change is `git -C {wt} show {sha}`, against {base}."
    stat = git(wt, "diff", "--stat", *sides)[1] if sides else ""
    parts.append(what + (f"\n\n {stat}" if stat else ""))   # git()'s strip took its first line's indent
    earlier = earlier_rounds(t, sha)
    if earlier and answer:
        earlier[-1] = {**earlier[-1], "answer": answer}   # its worker's answer to the newest round, given with this start
    tmp = t.get("tmp")
    if cont:
        # dmalis/shepherdr#1149: it already holds every earlier round it gave: only its own last findings and what to do
        parts.append(review_continue.own_words(cont, answer) + "\n\n" + review_continue.ASK)
    elif earlier:
        parts.append(review_since.earlier_words(earlier, os.path.join(tmp, f"review-{launch}-earlier.md")
                                                if tmp and os.path.isdir(tmp) else None))
    if note and earlier and earlier[-1]["head"] == sha:
        parts.append("The newest round above, on this same commit, found what must be fixed, and your worker disputes it "
                     "below: judge each finding again, on the code.")
    if note:
        parts.append("Your worker's own words on those findings (its reasons, not a reviewer's):\n" + cut(note, EARLIER_MAX))
    if context:
        parts.append("What your worker's own checks showed (your sandbox can't run those that need a unix socket):\n"
                     + cut(context, CONTEXT_MAX))
    if issues:
        parts.append(issues)   # dmalis/shepherdr#543: the task's issues and planned description, read for it
    from .review_proof import words as proof_words   # dmalis/shepherdr#678: its proof's files, for its sandbox to read
    shown = proof_words(s, t)
    if shown:
        parts.append(shown)
    from .vision import reviewer_part   # dmalis/shepherdr#581: the copy its worker got, checked in this round
    seen = reviewer_part(s, t)
    if seen:
        parts.append(seen)
    from .build_to_last import reviewer_part as lasting   # dmalis/shepherdr#794: read it as whoever changes it next
    lasting = lasting(s, t)
    if lasting:
        parts.append(lasting)
    if landing.covers(t):
        # dmalis/shepherdr#730: the person's Ask me first list (ban risk built in, unless Ban risk is off: #801)
        # replaces the risk line; with nothing on it, the reviewer is asked for no such line
        asked = landing.prompt_words(s, t)
        parts.append("Your findings are your last message: must-fix apart from follow-up, each with its proof and its "
                     "level. " + (asked + " Herdr reads it: an item named, or no such line, waits for the person before "
                                  "an automatic merge. " if asked else "") + "Then, last, the verdict line: the word "
                     "Verdict and a colon, then must fix when any finding is at or above the Must fix level, else "
                     "nothing to fix. " + COULDNT_RUN_ASK + "Herdr records that message as this round, word for word.")
        return "\n\n".join(parts)
    parts.append("Your findings are your last message: must-fix apart from follow-up, each with its proof and its level. End "
                 "that message with two lines of their own, in this order. First the risk line: the words Risky change and a "
                 "colon, then yes and a few words on why when merging the task's whole change (against its base, not only what this round reads) with no person looking could lose or "
                 "corrupt people's data, money or accounts, change security, sign-in, permissions or payments, migrate or "
                 "delete stored data, or be hard to undo; else just no, with nothing after it. Herdr reads it: a yes, anything but a plain no, or no such line, waits for the person before an "
                 "automatic merge. Then, last, the verdict line: the word Verdict and a colon, then must fix when any finding "
                 "is at or above the Must fix level, else nothing to fix. " + COULDNT_RUN_ASK + "Herdr records that message as "
                 "this round, word for word.")
    return "\n\n".join(parts)


_ASK = object()   # start's `plan` not given: it asks review_continue itself


def start(s, t, wt, sha, round_no, rounds, context=None, note=None, final=False, design=None, answer=None, reviewer=None,
          slot=None, launch_id=None, last="round", plan=_ASK):
    """Starts the reviewer on sha (the task's HEAD) as the worker's own child and keeps its launch row. Returns it.
    final: the final check (#5), one more round once all are used. design: (its copy's path, its text, its hash), a
    design to review before it is built (review_design.py): a design round, which uses none of the review rounds.
    answer (#578, --answer): what its worker changed for each finding of the newest round, kept on that round.
    reviewer, slot (#730, review_slots.py): one of several reviewers, {agent, command} and its number (2 on: named
    <task>-review-2 and so on, as upstream's worker.md names them), launch_id: its launch id, saved with its round
    before this starts it (review_slots.adopt finds it by that label after a crash mid-start); last: the round it reads
    on from (prompt_for's)."""
    from .review_since import ANSWER_MAX
    answer = str(answer).strip() if answer else None
    if answer and len(answer) > ANSWER_MAX:
        # never cut: a cut answer loses its last findings' replies, so it is refused before anything starts
        raise Fail(f"Your --answer is {len(answer):,} characters, more than the {ANSWER_MAX:,} Herdr keeps whole: say for "
                   "each finding what you changed, or why not, in fewer words (your reviewer reads the code itself), "
                   "and run the same command again. Nothing was started.")
    # the Reviewer its brief gave (stamped by brief_words), so a later sign-in check never swaps its CLI
    rv = reviewer   # dmalis/shepherdr#730: one slot's own Reviewer line, when a round has several
    if not rv:
        rv = t.get("review_reviewer") or reviewer_row(s, t)
    if not rv:
        raise Fail(f"{s.name(t)} has no Reviewer command in its settings, so Herdr can't start its reviewer: ask the person "
                   "with your question tool.")
    base = t.get("base") or "main"
    if not design and not last_round(t, wt, sha, final) and not fork_of(wt, base, sha):
        # every diff its reviewer reads has two commits, never the working files
        raise Fail(f"Herdr can't find {base} (this task's base branch) here, so it can't say what your change is: run "
                   f"`git -C {shlex.quote(wt)} fetch origin {base}`, then reviewed again. No reviewer started.")
    launch = launch_id or "rv-" + secrets.token_hex(6)
    key = s.key(t)
    # as the brief names it (wait-for's HELPER), its label the task's key; a design round beside a code round
    name = f"{s.ref(t).lower()}-review" + ("-design" if design else f"-{slot}" if slot and slot > 1 else "")
    other = hc_json("get", name)
    if other and other.get("state") == "live":
        raise Fail(f"A reviewer named {name} is still running ({other.get('address')}), not one Herdr started for this round: "
                   f"wait for it to end, or end it (`hc kill {name}`), then run reviewed again. Herdr starts your reviewer itself.")
    agent = rv.get("agent") or "claude"
    # dmalis/shepherdr#543: what its sandbox can't fetch from GitHub, in a file it can read
    from . import review_issues
    issues_file, issues = review_issues.write(s, t, wt, launch)
    # dmalis/shepherdr#623: the vision answers its reviewer is given there, for the hand-in to compare
    from .vision import seen_by_reviewer
    seen_answers = None if design or not issues_file else seen_by_reviewer(t, review_issues.given(s, t))
    # dmalis/shepherdr#1149: round 2 and later resume the session of the reviewer that gave the round before (when the
    # switch is on and that session can be resumed), else start fresh and say why
    again = plan if plan is not _ASK else (None if design else review_continue.plan(
        s, t, last_round(t, wt, sha, final) if last == "round" else last, sha, agent, final, note=note, answer=answer))
    cont = again if again and again.get("session") else None
    if design:
        prompt = review_design.prompt_for(s, t, wt, sha, launch, design, issues)
    else:
        prompt = prompt_for(s, t, wt, sha, launch, round_no, rounds, context, note, final, issues, answer, last=last, cont=cont)
    argv = expand(rv["command"])
    from . import codex_trust  # dmalis/shepherdr#784: Trust task folders, the task's own worktree only
    argv = codex_trust.trusted(s, t, argv, wt, t.get("space"))
    from .launch import bounded, walled
    # dmalis/shepherdr#1069: inside the execution boundary its Codex runs without its own sandbox (which can't start
    # there), and the wall gives it a read-only view of its task instead; elsewhere as it is
    argv, view = walled(argv, agent)
    if cont:
        argv = [*argv, *review_continue.resume_args(cont["kind"], cont["session"])]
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
    # dmalis/shepherdr#544: it outlives its worker, so a restart (switch, resume) leaves its round running for the next
    # worker (start_again tells it); the task's end ends it (end_orphans)
    hc_argv = ["hc", "run", "--bg", "--json", "--name", name, "--cwd", wt, *(["--parent", me, "--outlive-parent"] if me else []),
               "--label", f"shepherdr.task={key}", "--label", "shepherdr.role=reviewer", "--label", f"shepherdr.agent={agent}",
               "--label", f"shepherdr.review={launch}",
               # final check: its design file, for the watchdog's retry words (reviewers.message)
               *(["--label", f"shepherdr.review.design={design[3]}"] if design and len(design) > 3 else []), "--",
               # inside the execution boundary where the machine requires it (docs/boundary.md): herdr-core starts it,
               # outside its worker's own sandbox
               *bounded([*argv, prompt], wt, rw=[tmp] if tmp else [], made=t.get("worktree_own"), view=view,
                        here=t.get("mode") != "worktree")]
    from .launch_gate import task_start  # dmalis/shepherdr#754: a provider's stop on its task or schedule, read now
    try:
        r = task_start(s, t, hc_argv[1:], run_with=run, timeout=HC_S)
    except subprocess.TimeoutExpired:
        raise Unsure(f"hc run didn't answer in {HC_S} s, so Herdr doesn't know whether your reviewer started: run reviewed "
                   f"again (if {name} did start, it says so).")
    try:
        got = json.loads(r.stdout or "")
    except ValueError:
        got = None
    if r.returncode != 0 or not isinstance(got, dict) or not got.get("address"):
        said = (r.stderr or r.stdout or "").strip()
        from .machines import SANDBOX_WORDS
        if SANDBOX_WORDS.search(said):   # a Codex worker's sandbox: shepherdr-task's own commands run escalated (OWN)
            raise Fail("A sandbox keeps reviewed from reaching Herdr, so no reviewer started: run it again outside the "
                       "sandbox (Codex: with sandbox_permissions \"require_escalated\"; it runs without asking).")
        if r.returncode == 0:   # hc said it ran, but not where: maybe started
            raise Unsure(f"hc run gave no address for {name}, so Herdr doesn't know whether your reviewer started: run "
                         "reviewed again (if it did start, it says so).")
        raise Fail(f"Herdr couldn't start your reviewer: {said[:300] or 'hc run failed'}. "
                   "It is no review round. Run reviewed again once; if it fails again, ask the person with your question tool.")
    from .vision import reviewer_gets as vision_in
    row = {"id": launch, "sha": sha, "round": round_no, "agent": agent, "name": name, "address": got["address"], "at": now(),
           "state": "running", "command": rv["command"], "argv": argv, "prompt": keep, "cwd": wt,
           **review_continue.row_note(again),   # #1149: continued round N's reviewer, or why it started fresh
           **({"log": cont["log"]} if cont else {}),   # its resumed session's log: this turn is its last
           "hc": hc_argv[:-1],   # #255: the whole launch but its prompt (that is its file)
           **({"design": True, "design_file": design[0], "design_hash": design[2]} if design else
              line_asked(s, t)),    # #266: its prompt asks for the risk line (#730: Ask me first), so its record carries one
           **({"final": True} if final else {}),
           **({"vision": True} if not design and vision_in(s, t) else {}),   # dmalis/shepherdr#581: for its hand-in
           **({"vision_seen": seen_answers} if seen_answers and not design and vision_in(s, t) else {}),   # #623
           **({"dispute": note} if note and not design else {})}   # #578: carried into a retry on the person's go-ahead
    t.setdefault("review_launches", []).append(row)
    del t["review_launches"][:-20]
    prev = earlier_rounds(t, sha) if answer and not design else []
    if prev:
        prev[-1]["answer"] = answer   # #578: its worker's answer to that round, for every later round
    s.dirty = True
    return row


def shown_command(row):
    """The launch as a command line, for show and for a worker that lost it (#255), its prompt by its file."""
    hc = row.get("hc") or ["hc", "run", "--bg", "--name", row.get("name") or "", "--cwd", row.get("cwd") or "",
                           "--label", "shepherdr.role=reviewer", "--label", f"shepherdr.review={row.get('id')}", "--",
                           *(row.get("argv") or [])]
    return shlex.join(hc) + " " + (f"\"$(cat {shlex.quote(row['prompt'])})\"" if row.get("prompt") else "<its prompt>")


# ---- a worker restart (dmalis/shepherdr#544) ---------------------------------------------------------------------

@notice  # dmalis/shepherdr#653: Herdr's own words in a restarted worker's first message, never someone writing to an ask
def still_running_words(s, t):
    """What a worker that takes over (switch, resume, a restart with a message) hears of a review round still running:
    its reviewer outlived the worker it replaces (start: --outlive-parent), so it waits for it and records it; "" when
    none runs. A reviewer that ended with its old worker before its answer (one started before it outlived them) is
    marked failed here, so the new worker's one `reviewed` starts the same round again: no round is used."""
    if not on(t):
        return ""
    from .launch import own_path
    ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
    said = []
    # #730: a round's several reviewers, each on its own (review_slots.step reads what this marks)
    from .review_slots import current
    for design, row in [(d, x) for d in (False, True) for x in (running_all(t) if not d and current(t) else [running(t, d)])
                        if x]:
        name = row.get("name") or row.get("address")
        cmd = f"`{ht} reviewed {ref} --folder {folder}" + (
            f" --design {shlex.quote(row['design_path'])}`" if design and row.get("design_path") else
            " --design <your design file>`" if design else "`")
        which = "your design round" if design else f"review round {row.get('round')}"
        k = hc_json("get", row["address"]) if row.get("address") else None   # #730: one found by its log alone
        if k and k.get("state") == "live":
            said.append(f"Your reviewer {name} is still at work on {which} (commit {row['sha'][:7]}): Herdr left it running "
                        f"when your agent restarted, and it is yours now. Don't start another: wait for it with "
                        f"{wait_line(name, ht)}, then run {cmd}: Herdr records its own findings.")
            continue
        words, why = answer_of(s, t, row, k)[:2]
        if words is not None:
            said.append(f"Your reviewer {name} gave its answer on {which} (commit {row['sha'][:7]}) before your agent "
                        f"restarted: run {cmd} and Herdr records it.")
            continue
        if why == "an error" or status_state(k) == "error":
            # review round 1: an error (its log's, or hc's own status with no log) may be its provider's refusal: it stays
            # one across the restart, never started again without the person (docs/agents-and-terms.md)
            row["state"], row["why"], row["refused"] = "failed", "an error", True
            s.dirty = True
            choices = (f"Once they say to try again, they run {cmd[:-1]} --go-ahead \"<their own words>\"`{THEMSELVES}; else build without "
                       "the design round, and say so in your summary." if design else REFUSED_CHOICES.format(again=cmd[:-1]))
            said.append(f"Your reviewer {name} on {which} (commit {row['sha'][:7]}) ended in an error before its findings, "
                        "which can be its provider refusing it: no round used, and Herdr doesn't start it again on its own. "
                        f"Ask the person with your question tool, saying what failed. {choices}")
            continue
        row["state"], row["why"] = "failed", "restarted"
        s.dirty = True
        said.append(f"Your reviewer {name} on {which} (commit {row['sha'][:7]}) ended with the agent you replace, before "
                    f"its findings: no round used. Run {cmd} and Herdr starts it again on the same round.")
    return " ".join(said)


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
        words, w = review_log.first_answer(log, row["id"], resumed=bool(row.get("continued")))
        if w != "not this launch":
            return words, w, log
        why = w
    return None, why, None


def status_state(k):
    """hc's agent status word: `status` is a dict with a state, or (as `hc ls` may give it) the bare word."""
    st = (k or {}).get("status") if isinstance(k, dict) else None
    return st.get("state") if isinstance(st, dict) else st if isinstance(st, str) else None


def at_rest(k):
    """A live reviewer between turns (its answer given, nothing typed to it since): safe to end."""
    from .agent_word import rests_clean
    return rests_clean(k)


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


def exit_of(row, k, log=None):
    """dmalis/shepherdr#775: how a reviewer that gave no findings ended, as herdr-core and its log say (only read: its
    record, its screen, live or finished, and its log; never typed to): {ran_s, status, tail}, each only when known.
    ran_s: from herdr-core's own start and end (created_ms, finished_ms) once it ended, never the time Herdr read it."""
    out = {}
    k = k if isinstance(k, dict) else None
    ended = (k or {}).get("finished_ms") if (k or {}).get("state") != "live" else None
    start = (k or {}).get("created_ms") or row.get("at")
    if isinstance(start, (int, float)) and start:
        end_at = ended if isinstance(ended, (int, float)) and ended >= start else now() if (k or {}).get("state") == "live" else None
        if end_at:
            out["ran_s"] = max(0, int((end_at - start) // 1000))
    if k:
        code, st = k.get("exit_code"), status_state(k)
        out["status"] = ("its terminal was still open" + (f", {st}" if st else "") if k.get("state") == "live" else
                         "its terminal had ended" + (f" (exit code {code})" if code is not None else "")
                         + (f" (signal {k['signal']})" if k.get("signal") else ""))
    elif row.get("address"):
        out["status"] = "Herdr no longer had its terminal"
    text = ""
    if k and row.get("address"):
        from .reviewers import screen_text   # a finished terminal's screen reads too (hc read)
        try:
            text = screen_text(row["address"]) or ""
        except Exception:   # only a reading: never what fails the record
            text = ""
    lines = [" ".join(x.split()) for x in text.splitlines() if any(c.isalpha() for c in x)]
    if not lines and (log or row.get("log")):
        lines = [" ".join(x.split()) for x in review_log.last_words(log or row["log"]).splitlines()
                 if any(c.isalpha() for c in x)]
    if lines:
        out["tail"] = " / ".join(lines[-3:])[-200:]
    return out


def doing_first(row, k):
    """What a live reviewer does before its first turn ended (reviewer_start.first_turn), its screen read once."""
    if not k or not row.get("address"):
        return None
    from .reviewer_start import first_turn
    from .reviewers import screen_text
    try:
        text = screen_text(row["address"])
    except Exception:   # only a reading: never what fails reviewed
        text = None
    return first_turn(k, text)


def collect(s, t, row, note=None):
    """Reads the launch's reviewer: (record, None, its hc record) once its first turn's answer is in its log, or
    (None, why, k): "waiting" while there is none yet, else why there never will be (the launch failed). Its caller
    saves the round, then ends the reviewer (end)."""
    k = hc_json("get", row["address"]) if row.get("address") else None   # #730: one found by its log alone
    if k is None and row.get("address") and row.get("round_id"):
        # #730, the Assistant's check: a failed `hc get` is unknown, never "ended"; gone only when herdr-core answers
        # its label lookup without it (one reviewer keeps upstream's reading)
        got = hc_json("ls", "--label", f"shepherdr.review={row.get('id')}")
        if not isinstance(got, dict):
            return None, "waiting", None
        k = next(iter(got.get("terminals") or []), None)
        if status_state(k) == "error" and row.get("state") != "failed":
            # #730, the Assistant's check: found by its label after `hc get` failed, ended in an error: the refusal is
            # recorded first, before anything below can fail; its log, if any, may still give findings
            row["state"], row["why"] = "failed", "an error"
            s.dirty = True
    live = bool(k) and k.get("state") == "live"
    error = status_state(k) == "error"
    if live and not (k.get("turn") or 0) and not error:
        return None, "waiting", k   # before the end of its first turn: starting, a start screen, or at work
    words, why, log = answer_of(s, t, row, k)
    if log and row.get("log") != log:
        row["log"] = log
        s.dirty = True
    if words is None:
        if error:
            # review rounds: hc says it ended in an error and its log has no findings (none yet, no log, or a turn
            # that ended without words): maybe its provider's refusal, never started again without the person
            why = "an error"
        if live and not error and why in ("no answer yet", "no log"):
            if not at_rest(k):
                row.pop("quiet_since", None)
                return None, "waiting", k   # at work (or someone typed to it): its log says when its answer ended
            # at rest past its first turn and its log still has no finished answer: a moment to write it, then failed
            since = row.setdefault("quiet_since", now())
            s.dirty = True
            if now() - since < LOST_MS:
                return None, "waiting", k
        if row.get("continued") and why == "not this launch" and not error and not live:
            # dmalis/shepherdr#1149: its CLI ended without the new turn in the session's log (it wouldn't resume it): the
            # next round starts a fresh reviewer and says why, never the same session again
            t.setdefault("review_unresumable", []).append(row["continued"].get("session"))
            row["resume_failed"] = True
        row["state"], row["why"] = "failed", why
        row["exit"] = exit_of(row, k, log)   # dmalis/shepherdr#775: how it ended, for its card
        s.dirty = True
        if live and (at_rest(k) or error):
            end(row, k)   # no round of its own; one at work on a turn someone typed is left alone
        return None, why, k
    if review_log.verdict(words) == "couldnt_run":
        # dmalis/shepherdr#1069: it read nothing (its sandbox failed to start, say), as its own verdict line says: no
        # verdict on the change and no round used, a failed launch like one that never answered (review_ledger counts
        # it under could not run); its words stay on its launch for the card
        row["state"], row["why"] = "failed", COULDNT_RUN
        row["exit"] = {**exit_of(row, k, log), **({"tail": review_log.couldnt_run_why(words)}
                                                   if review_log.couldnt_run_why(words) else {})}
        s.dirty = True
        if live and at_rest(k):
            end(row, k)
        return None, COULDNT_RUN, k
    rec = {"round": None, "result": "report", "text": review_log.kept(words), "head": row["sha"], "launch": row["id"],
           "verdict": review_log.verdict(words), "log": log, "at": now(), "by": row.get("address"),
           # dmalis/shepherdr#730: one of several reviewers: its whole answer, for its slot (review_slots.whole)
           **({"whole": words} if row.get("round_id") else {}),
           **{k: row[k] for k in ("continued", "fresh_why") if row.get(k)},   # dmalis/shepherdr#1149
           **({"continued_words": review_continue.words(row)} if row.get("continued") or row.get("fresh_why") else {}),
           **({"note": " ".join(str(note).split())[:2000]} if note else {}),
           # #5: the final check's record, read like any other; only rounds_used() leaves it out (a round the person adds
           # later is a whole one)
           **({"final": True} if row.get("final") else {}),
           # dmalis/shepherdr#623: the vision answers it was given, kept with the round (its launch row may be dropped)
           **({"vision_seen": row["vision_seen"]} if row.get("vision_seen") else {}),
           # #266: the risk line, required where its prompt asked for it (None: none given, which holds as a yes)
           **({"risk": review_log.risk(words)} if row.get("risk_line") else {}),
           # dmalis/shepherdr#730: its Ask me first line ([] for none; None: no line, which holds for the person)
           # #1116: a line it gave unasked (Ban risk off, no items of the person's) is kept too, never discarded:
           # landing.whose judges it (words off the list: its Assistant's; ban risk: said as holding nothing)
           **({"ask_first": landing_parse(words, bool(row.get(landing_explicit())))} if row.get("ask_first_line") else
              {"ask_first": volunteered} if (volunteered := landing_parse(words)) else {})}
    row["state"] = "recorded"
    s.dirty = True
    return rec, None, k


def verdict_word(rec):
    if rec.get("waived") and rec.get("verdict") == "clear":
        # #730: a reviewer skipped on the person's word gave no verdict of its own: never a plain "nothing to fix"
        return "nothing to fix from the reviewers that judged it; one was skipped on the person's word, with no verdict"
    return {"must_fix": "must fix", "clear": "nothing to fix"}.get(rec.get("verdict"), "none (it gave no Verdict line)")


COULDNT_RUN = "couldn't run"
# dmalis/shepherdr#1069: a reviewer that read nothing says so, never a must-fix "review incomplete": no round is used
COULDNT_RUN_ASK = ("If you couldn't run a single command to read the change (your sandbox failed to start, say), give no "
                   "findings: your verdict is couldn't run, then a dash and what failed. ")
WHY = {"cut off": "its turn was cut off", COULDNT_RUN: "it couldn't run here (its verdict says it read nothing)", "an error": "it ended in an error", "no words": "it ended with no words",
       "not this launch": "its log is another run's", "no log": "Herdr found no log of it",
       "no answer yet": "it ended before its answer",
       "restarted": "it ended with the agent it belonged to (a restart)",   # #544
       # dmalis/shepherdr#741: hc run never said whether it began (it may have, and its provider may have refused it)
       "unconfirmed": "it didn't confirm its start (Herdr couldn't tell whether it began)"}
# dmalis/shepherdr#548: the person's two answers to a refused reviewer, each one command ({again}: reviewed, unclosed)
UNCONFIRMED_WORDS = ("didn't confirm its start: hc run never said whether it began (it may have, and its provider may "
                     "have refused it)")


def unconfirmed(s, t, launch, sha, round_no, final, go_ahead=None):
    """dmalis/shepherdr#741: a start `hc run` never confirmed (start() raised Unsure), kept as a failed launch row, so
    the next reviewed reads it as the person's (review_without.refused) instead of starting a second reviewer."""
    rv = t.get("review_reviewer") or reviewer_row(s, t) or {}
    t.setdefault("review_launches", []).append(
        {"id": launch, "sha": sha, "round": round_no, "agent": rv.get("agent") or "claude",
         "name": f"{s.ref(t).lower()}-review", "at": now(), "state": "failed", "why": "unconfirmed", "unsure": True,
         **({"final": True} if final else {}), **({"go_ahead": go_ahead} if go_ahead else {})})   # whole (#598)
    del t["review_launches"][:-20]
    s.dirty = True


# SD-576 (dmalis/shepherdr#750): a refused reviewer starts again only on the person's own command, run by them: words
# an agent passes on from its terminal are never their go-ahead (AGENTS.md "Nothing that risks a ban")
THEMSELVES = (" themselves, in their own terminal (Herdr takes a go-ahead only from the person's own command, never from "
              "an agent's terminal; it starts that reviewer once), then you run reviewed to wait for it")
AGENT_GO = ("--go-ahead is the person's own: only their own command starts a reviewer that ended in an error (maybe its "
            "provider refusing it) again, never words passed on from an agent's terminal. Nothing was started. Ask the person "
            "to run, in their own terminal: {cmd} --go-ahead \"<their own words>\"; then run reviewed to wait for it.")


def go_ahead_by_agent(args):
    """`reviewed --go-ahead` from anyone but the person (an agent's terminal, the Assistant's): the words to refuse it
    with, else None. The person's go-ahead is their own action (vision_hold.by_person), never words relayed for them."""
    if getattr(args, "go_ahead", None) is None:
        return None
    from .vision_hold import by_person
    if by_person(args):
        return None
    cmd = f"shepherdr-task reviewed {getattr(args, 'id', '<task>')}"
    if getattr(args, "design", None) is not None:
        cmd += " --design <the design file>"
    return AGENT_GO.format(cmd=cmd + "".join(f" --reviewer {r}" for r in getattr(args, "reviewer", None) or []))


# dmalis/shepherdr#548: the person's two answers to a refused reviewer, each one command ({again}: reviewed, unclosed)
REFUSED_CHOICES = ("Offer them two choices. Try again: once they say so, they run {again} --go-ahead \"<their own words>\"`"
                   + THEMSELVES + ". Hand it "
                   "in without review: once they say so, run {again} --without \"<their own words>\"`, then say ready (its "
                   "card and pull request say no review ran and why, and the person merges it).")


# ---- reviewed ---------------------------------------------------------------------------------------------------

def cmd_reviewed(args):
    """`reviewed` for a task this covers: starts its reviewer, says it is still at work, or records its answer. Returns
    False (nothing done) for any other task, which then records as before."""
    agent = go_ahead_by_agent(args)
    if agent:
        raise Fail(agent)   # SD-576: before anything is read or started, a code round's, a design round's or a slot's
    if getattr(args, "proof", None):
        return False   # dmalis/shepherdr#423: an artifact's round keeps its own path
    if getattr(args, "design", None) is not None:
        # feedback c9ffcc8272: a design round before building, beside the code rounds and none of them
        return review_design.cmd(args)
    from . import hand_in
    from .launch import own_path
    from .agents import STATUSES
    from .review_ledger import newer_words, rounds_this_run, rounds_used, work_tree, work_words
    with open_store(args) as s:
        t = s.find(args.id)
        if not on(t):
            return False
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}).")
        ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
        again = f"`{ht} reviewed {ref} --folder {folder}`"
        review, rounds = review_limits(s, t)
        if not review:
            raise Fail(f"Review is off for {s.name(t)}: there is no round to record.")
        if getattr(args, "pr_body", None) is not None:
            hand_in.pr_words(t, argparse.Namespace(pr_title=None, pr_body=args.pr_body))   # #543: the description it checks
            s.dirty = True
        if getattr(args, "commit", None):
            raise Fail(f"Herdr records each round on the commit it started your reviewer on, so --commit isn't needed: run "
                       f"{again}.")
        if getattr(args, "vision", None) is not None:
            # dmalis/shepherdr#623: the answers its reviewer saw are read from the copy of the description it was given
            raise Fail("Herdr keeps the vision answers your reviewer is given, from the vision part of your planned pull "
                       f"request description (--pr-body), so --vision isn't needed: run {again}.")
        where, branch = work_tree(s, t, getattr(args, "folder", None))
        wt = t.get("worktree")
        from .research_review import no_commit_of_its_own
        if not running(t) and no_commit_of_its_own(s, t, wt, where):
            # layer 8 (#832): no commit of its own and no artifact named (--proof keeps #423's artifact round): Review
            # skips it, never a round no reviewer ran
            # Checks preflight before start: a research task's work is its artifact, reviewed at one version through
            # #423's path (research_review.py); Herdr starts reviewers only on a commit, so its worker starts this one
            from .research_review import artifact
            try:
                art = artifact(s, t)
            except Fail:
                art = None
            if art:
                ver = f", v{art['version']}" if art.get("version") else ""
                raise Fail(f"{s.name(t)} has no commit of its own: its work is its artifact {art['title']} ({art['id']}"
                           f"{ver}), so its round reads that version, never a commit, and Herdr starts reviewers only on a "
                           "commit. Start your reviewer yourself, as the Review rule says (`hc run --bg` with `--label "
                           "shepherdr.role=reviewer`, read-only), give it that artifact's files (`shepherdr-artifact show "
                           f"{art['id']}` says where) in place of a diff, then record its findings with "
                           f"`{ht} reviewed {ref} --folder {folder} --proof {art['id']} --report \"<its findings in a line>\"`"
                           ": recorded on that version. Nothing was recorded now.")
            raise Fail(f"{s.name(t)} has no commit of its own, so there is nothing to review: Review skips it and "
                       f"nothing was recorded. If its work is an artifact, publish it and run {again} again: its round "
                       "then reads that artifact's version. Otherwise run ready: with nothing to merge it closes as its "
                       "Merge setting says.")
        head = git(where, "rev-parse", branch)[1] if where else None
        if not where or not head or not wt or not os.path.isdir(wt):
            raise Fail(f"{s.name(t)}'s worktree isn't here, so there is no commit to review.")
        used = rounds_used(t)
        out = {"round": used, "rounds": rounds}
        row = running(t)
        rnd = review_slots.current(t)   # #730: an open round of several reviewers, each on its own
        picked = getattr(args, "reviewer", None)
        if picked and not review_slots.several(t):
            raise Fail(f"{s.name(t)} has one reviewer: --reviewer is only for a task with several. Nothing was changed.")
        if picked and getattr(args, "without", None) is None and getattr(args, "go_ahead", None) is None:
            raise Fail("--reviewer names the reviewer the person's --go-ahead or --without is for: give it with one of "
                       "them. Nothing was changed.")
        if getattr(args, "without", None) is not None and not rnd and review_slots.several(t) and not row:
            # #730: with several reviewers, the person's word names a reviewer of an open round
            raise Fail(f"With several reviewers, --without goes with an open round: run {again} (it starts each reviewer "
                       "that may run and says which wait for the person), then --without with their words and --reviewer "
                       "<cli>, naming the one to go on without.")
        if getattr(args, "without", None) is not None and not rnd:
            # dmalis/shepherdr#548: the person's word to hand it in without review, after a refused reviewer
            from .review_without import hand_in
            if row:
                raise Fail(f"Your reviewer {row.get('name')} is still running (commit {row['sha'][:7]}): wait for it with "
                           f"{wait_line(row.get('name'), ht)}, then run {again}. --without is only for after "
                           "a reviewer its provider refused.")
            text = hand_in(s, t, head, args.without, out)
            v = view(s, t)
        elif rnd or row:
            slots_said = None
            if rnd:
                # #730: each reviewer read on its own; the round is recorded once every one has its outcome
                rec, slots_said, ended_how = review_slots.advance(s, t, wt, rnd, args, rounds, again, ht, head, out)
                why, k = (None if rec else "slots"), None
            else:
                rec, why, k = collect(s, t, row, getattr(args, "report", None))
            if rec:
                rec["round"] = used + 1
                review_ledger.record(t, rec, s)
                skipped = review_slots.skipped(t) if rnd else []
                if rnd:
                    t.pop("review_without", None)   # #730: a round recorded since: the hand-in says what it found now
                if not rnd:
                    from .settings import reviewer_ran   # dmalis/shepherdr#601: its reviewer did start
                    reviewer_ran(t, row.get("agent"))
                t.pop("review_out", None)
                tip = git(where, "rev-parse", branch)[1]
                newer = bool(tip and tip != rec["head"])
                more = review_decide.final_left(t)   # #558: one more final check may still read its fix
                then, asked = "", None
                if rec.get("final") and rec.get("verdict") is None:
                    # #5: no verdict passes nothing: Needs you, its words in the wait
                    t["review_out"] = now()
                    asked = review_decide.wait(s, t, f"the final check on {rec['head'][:7]} gave no verdict line")
                    then = FINAL_NO_VERDICT
                elif rec.get("final") and (rec.get("verdict") == "must_fix" or newer) and more:
                    # #558: its fix (or what changed while it read) gets one more final check, on its own
                    then = (FINAL_FOUND_AGAIN if rec.get("verdict") == "must_fix" else FINAL_NEWER_AGAIN.format(
                        tip=tip[:7])).format(again=again, which=review_decide.nth(review_decide.finals_used(t) + 1))
                elif rec.get("final") and (rec.get("verdict") == "must_fix" or newer):
                    # #5, #558: the last final check: Needs you, never ready, its findings in the one wait
                    t["review_out"] = now()
                    asked = review_decide.wait(
                        s, t, f"the last final check found a must-fix on {rec['head'][:7]}" if rec.get("verdict") == "must_fix"
                        else f"the branch moved on to {tip[:7]} while the last final check read {rec['head'][:7]}")
                    then = FINAL_FOUND if rec.get("verdict") == "must_fix" else FINAL_NEWER.format(tip=tip[:7])
                if asked:
                    then += review_decide.asked_words(asked)
                elif rec.get("verdict") == "must_fix" and (more if rec.get("final") else
                                                            used + 1 < rounds or (final_check(s, t)[0] and more)):
                    then += ANSWER_WORDS.format(again=again[:-1])   # #578: the next round reads it beside the findings
                elif rec.get("verdict") == "must_fix" and not (rec.get("final") or newer or final_check(s, t)[0]):
                    # Feedback e5066f7a42: the last round found a must-fix: the one step left, said here, not at ready
                    then += NO_ROUNDS_LEFT.format(rounds=rounds, sha=rec["head"][:7], then=(
                        f" When review isn't fully green: {landing.WORKER_LEFT[landing.not_green(s, t)[0]]}." if landing.new(t) else ""))
                if hasattr(s, "save"):
                    s.save()   # the round is kept before anything else can fail (its reviewer ended or not)
                if rnd:
                    how = ended_how()   # #730: each slot's reviewer, ended once the round is kept
                else:
                    ended = end(row, k)
                    how = {"ended": f"{row.get('name')} ended", "gone": f"{row.get('name')} had ended",
                           "left": f"{row.get('name')} left running: it is at work on a later turn, so it wasn't interrupted; "
                                   f"end it once it rests (`hc kill {row.get('name')}`)"}[ended]
                which = (f"the final check ({review_decide.nth(review_decide.finals_used(t))}, one more round after all "
                         f"{rounds})" if rec.get("final") else f"review round {used + 1} of {rounds}")
                text = (f"{s.name(t)}: {which} recorded for commit {rec['head'][:7]}, from your "
                        + (f"reviewers' own logs, each on its own ({review_slots.outcomes(rec['slots'])}; {how}). The "
                           "round's verdict (must fix when any reviewer's is)" if rnd else
                           f"reviewer's own log ({how}). Its verdict")
                        + f": {verdict_word(rec)}.{risk_words(rec, s, t)}"
                        # #730: a reviewer skipped on the person's word: no pass of its own, so the person merges it
                        + (f" {' and '.join(review_slots.cli(a) for a in skipped)} was skipped on the person's word and "
                           "hasn't judged the change since, so its merge waits for the person, whatever later rounds find "
                           "(until that reviewer judges it): say so in your ready details." if skipped else "")
                        + (newer_words(where, branch, rec["head"], rounds - used - 1) if not rec.get("final") else "")
                        + then + f"\n\nIts own words, as recorded:\n{rec['text']}")
                out.update(round=used + 1, recorded=True, verdict=rec.get("verdict"), head=rec["head"],
                           **({"final": True} if rec.get("final") else {}),
                           **({"risk": rec["risk"]} if "risk" in rec else {}),
                           **({"slots": review_slots.outcomes(rec["slots"])} if rnd else {}))
            elif slots_said is not None:
                text = slots_said   # #730: each reviewer's outcome so far, and the one next step
            elif why == "waiting":
                name = row.get("name") or row.get("address")
                first = doing_first(row, k)   # layer 6: at work, on its start screen or stopped, never only "not done"
                text = (f"{s.name(t)}: your reviewer {name} hasn't finished its first answer yet (commit {row['sha'][:7]}): "
                        f"no round yet." + (f" It {first['words']}." if first else "")
                        + f" Wait for it with {wait_line(name, ht)}, then run {again} again. If it "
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
            elif why == "an error":
                # an error may be its provider's refusal (a limit, a sign-in): never started again without the person
                # (docs/agents-and-terms.md, "A reviewer its provider refused")
                # dmalis/shepherdr#548: recorded as refused; the person may also hand it in without review
                row["refused"] = True
                s.dirty = True
                text = (f"{s.name(t)}: your reviewer {row.get('name')} (commit {row['sha'][:7]}) ended without its findings: "
                        f"{WHY[why]}, which can be its provider refusing it (a limit, a sign-in or a content filter). It is no "
                        "review round. Don't start it again and don't review with the other CLI: ask the person with your "
                        f"question tool, saying what failed. {REFUSED_CHOICES.format(again=again[:-1])}")
                out.update(failed=why, refused=True)
            else:
                said = (row.get("exit") or {}).get("tail") if why == COULDNT_RUN else None
                gone = ("its CLI wouldn't resume the last round's session (dmalis/shepherdr#1149), which is never tried again"
                        if row.get("resume_failed") else WHY.get(why, why))
                text = (f"{s.name(t)}: your reviewer {row.get('name')} (commit {row['sha'][:7]}) ended without its findings: "
                        f"{gone}{f' ({said})' if said else ''}. It is no review round. Run {again} to start it "
                        + ("as a fresh reviewer, and its record says why" if row.get("resume_failed") else "once more")
                        + "; if that one fails too, ask the person with your question tool, saying what failed.")
                out.update(failed=why)
            v = view(s, t)
        else:
            if git(where, "status", "--porcelain", "--untracked-files=no")[1]:
                raise Fail(f"{where} has uncommitted changes: commit them first, so your reviewer reviews a commit "
                           f"({head[:7]} is your HEAD now).")
            done = next((r for r in reversed(records(t)) if r.get("head") == head), None)
            # a must-fix verdict its worker disputes (--report: why) may be reviewed again, with those reasons, on a round
            fc = final_check(s, t)[0]
            from .review_without import holds, refused
            go_ahead = " ".join(str(getattr(args, "go_ahead", None) or "").split())
            slots_held = review_slots.several(t) and review_slots.held(t)   # #730: reviewers the person holds
            # dmalis/shepherdr#775: the one reviewer's newest start ended without a verdict (any way): the person's word
            # starts it again, the same rule as their Try again (retryable)
            if getattr(args, "go_ahead", None) is not None and not (go_ahead and (refused(t) or slots_held or (
                    not review_slots.several(t) and retryable(t)))):
                raise Fail(f"--go-ahead is only for after a reviewer that ended in an error (maybe its provider refusing "
                           f"it), with the person's own words to try again: run {again}.")
            # #578: only the person's --go-ahead starts it again, never a dispute's or an answer's words (--report, --answer)
            if refused(t) and not go_ahead:
                # its last start ended in an error, maybe its provider's refusal: started again only on the person's word
                if holds(t):
                    raise Fail(f"{s.name(t)}: the person said to hand it in without review after your reviewer was refused "
                               "(recorded): say ready. To have it reviewed after all, only on their word, they run "
                               f"{again[:-1]} --go-ahead \"<their own words>\"`{THEMSELVES}.")
                raise Fail(f"{s.name(t)}: your reviewer's last start "
                           + (f"{UNCONFIRMED_WORDS}," if refused(t).get("why") == "unconfirmed" else
                              "ended in an error, which can be its provider refusing it (a limit, a sign-in or a content "
                              "filter),")
                           + " so Herdr doesn't start it again on its own. Ask the person with your question tool. "
                           f"{REFUSED_CHOICES.format(again=again[:-1])}")
            # #578: the command Herdr prints for the retry carries no --report: a dispute the refused start was for goes on
            report = getattr(args, "report", None) or (go_ahead and (refused(t) or {}).get("dispute")) or None
            # #5: once the rounds are used, a dispute is the person's (they add a round), never the final check's
            disputed = done and done.get("verdict") == "must_fix" and report and not (fc and used >= rounds)
            more = review_decide.final_left(t)   # #558: a final check may still run (at most FINAL_MAX)
            if review_decide.covers(s, t, wt, head):
                # #558: the deciding side moved its must-fix to a follow-up on this commit: ready takes it
                f = review_decide.moved(t)
                text = (f"{s.name(t)}: the must-fix on this commit was moved to follow-up {f['issue']} by whoever decides "
                        f"for the task, so commit {head[:7]} needs no more review. Say ready, naming {f['issue']} in --details.")
                out.update(follow_up=f["issue"])
            elif done and not disputed:
                wrong = (DISPUTE_USED if fc and used >= rounds else "run reviewed with `--report \"<why>\"` to have it reviewed again "
                         "with your reasons (it uses a round)")
                text = (f"{s.name(t)}: your reviewer already reviewed commit {head[:7]} ("
                        + ("the final check" if done.get("final") else f"round {done.get('round')}") + "); its "
                        f"verdict: {verdict_word(done)}. Fix what must be fixed and commit (a new commit gets a new round "
                        "while rounds are left" + (", then a final check" if fc and more else "") + "), or say "
                        f"ready. A must-fix finding you judge wrong: {wrong}.")
                if go_ahead and done.get("verdict") == "must_fix" and not (fc and used >= rounds):
                    # #578: a retry the person allowed after a dispute whose start kept no words (a launch from before)
                    text += (f" Nothing was started. If the refused start was for a dispute, the person runs {again[:-1]} "
                             "--go-ahead \"<their own words>\" --report \"<why, as you said it then>\"`" + THEMSELVES + ".")
                out.update(already=head)
            elif not done and passed_for(s, t, wt, head):
                # #1178, #388: a clean merge of the base or Herdr's own restack of a reviewed commit: its review holds
                text = (f"{s.name(t)}: commit {head[:7]} only adds the base branch to a reviewed commit: its review holds, no "
                        "round used. Say ready.")
                out.update(carried=True)
            elif used >= rounds and not (fc and more):
                if fc:
                    t["review_out"] = now()   # #5: Needs you: the deciding side adds a round, or moves the must-fix
                    asked = review_decide.wait(s, t, f"commit {head[:7]} changed after the last final check, unreviewed")
                    s.dirty = True
                    if hasattr(s, "save"):
                        s.save()   # kept, though refused
                    raise Fail(FINAL_SPENT.format(name=s.name(t), rounds=rounds, sha=finals(t)[-1]["head"][:7])
                               + review_decide.asked_words(asked))
                raise Fail(f"All {rounds} review rounds of {s.name(t)} are used: that is the number the person asked for, so "
                           "no more review. Fix what the last round found at or above Must fix, commit, and say ready, writing "
                           "on the card (its details) that the last fix wasn't reviewed again.")
            else:
                final = used >= rounds   # #5, #558: all rounds used, Final check on, one left: a round of the last fix
                context = None
                if getattr(args, "context", None):
                    try:
                        with open(args.context, errors="replace") as f:
                            context = f.read(CONTEXT_MAX + 1)
                    except OSError as e:
                        raise Fail(f"Herdr couldn't read --context {args.context}: {e.strerror or e}.")
                which = (f"the final check ({review_decide.nth(review_decide.finals_used(t) + 1)}): one more round after "
                         f"all {rounds}, of your last fix" if final else f"round {used + 1} of {rounds}")
                if review_slots.several(t):
                    # #730: every reviewer of the round at once, each on its own; one that can't start never passes
                    rnd = review_slots.begin(s, t, wt, head, used + 1, rounds, context, report, final,
                                             answer=getattr(args, "answer", None), go_ahead=go_ahead or None,
                                             picked=picked)
                    text = review_slots.status_words(s, t, rnd, again, ht, lead=(
                        f"{s.name(t)}: started your reviewers on commit {head[:7]} ({which}, not recorded yet): "
                        f"{review_slots.outcomes(rnd['slots'])}."))
                    out.update(started=[x.get("name") for x in rnd["slots"] if x.get("state") == "running"],
                               launch=rnd["id"], head=head, slots=review_slots.outcomes(rnd["slots"]),
                               **({"final": True} if final else {}))
                else:
                    lid = "rv-" + secrets.token_hex(6)
                    try:
                        row = start(s, t, wt, head, used + 1, rounds, context, report, final,
                                    answer=getattr(args, "answer", None), launch_id=lid)
                    except Unsure:
                        # dmalis/shepherdr#741: maybe it began: kept as the person's, as one of several is
                        # (review_slots.launch), never started a second time by the next reviewed
                        unconfirmed(s, t, lid, head, used + 1, final, go_ahead)
                        row = None
                        text = (f"{s.name(t)}: your reviewer {s.ref(t).lower()}-review on commit {head[:7]} "
                                f"{UNCONFIRMED_WORDS}. It is no review round, and Herdr doesn't start it again on its "
                                "own: ask the person with your question tool, saying what failed. "
                                f"{REFUSED_CHOICES.format(again=again[:-1])}")
                        out.update(failed="unconfirmed", refused=True, head=head)
                    if row:
                        if go_ahead:
                            row["go_ahead"] = go_ahead   # the person's words it was started again on, kept with it whole (#598)
                        text = (f"{s.name(t)}: started your reviewer {row['name']} on commit {head[:7]} ({which}, "
                                f"not recorded yet). Wait for it with {wait_line(row['name'], ht)}, then run {again} "
                                "again: Herdr records its own findings.")
                        out.update(started=row["name"], launch=row["id"], head=head, **({"final": True} if final else {}))
            v = view(s, t)
        from .review_without import refresh
        refresh(s, t)   # dmalis/shepherdr#730: a card's details say each reviewer's outcome now, an open round's too
    say(args, {**v, **out}, text)
    return True


# dmalis/shepherdr#775: the card's Try again, the person's own action (never an agent's terminal)
RETRY_WORDS = "Try again (the person's tap on its card)"
RETRY_AGENT = ("Only the person retries a reviewer that waits for them, with Try again on its card or this command in "
               "their own terminal: never from an agent's terminal. Ask them with your question tool. Nothing was started.")


def retryable(t, agent=None):
    """dmalis/shepherdr#775: whether the person's Try again may start this reviewer: one of several that waits for
    them (review_slots.held, not skipped on their word), or the one reviewer whose newest launch this run ended with
    no verdict (refused, no words, cut off, unconfirmed). The card (service/reviewer-held.ts) offers it on the same
    rule, so a tap is never refused for one the card shows."""
    if agent:
        rnd = review_slots.current(t)
        if rnd and any(x.get("agent") == agent and x in review_slots.theirs(rnd) for x in rnd["slots"]):
            return True
        h = review_slots.held(t).get(agent)
        return bool(h) and not h.get("waived")
    last = next((x for x in reversed(launches(t)) if not x.get("design")), None)
    return bool(last) and not last.get("round_id") and last.get("state") == "failed" \
        and (last.get("at") or 0) >= (t.get("started") or 0)


def free_name(s, t, agent=None):
    """The person's Try again reuses the reviewer's terminal name: a held reviewer's own terminal still open there (one
    Herdr started for this task, a refusal on its screen) is ended first, only at rest (end(): no turn is ever cut).
    Fail when it is mid-turn or another's: nothing started, and the reviewer stays as recorded."""
    slot = next((i + 1 for i, x in enumerate(t.get("review_reviewers") or []) if isinstance(x, dict)
                 and x.get("agent") == agent), 1) if agent else None
    name = f"{s.ref(t).lower()}-review" + (f"-{slot}" if slot and slot > 1 else "")
    k = hc_json("get", name)
    if not (isinstance(k, dict) and k.get("state") == "live"):
        return
    labels = k.get("labels") or {}
    # a refusal's turn has ended in an error: at rest too, so nothing is cut
    rest = dict(k, status="idle") if status_state(k) == "error" else k
    if labels.get("shepherdr.task") == s.key(t) and labels.get("shepherdr.role") == "reviewer" \
            and end({"address": k.get("address") or name}, rest) == "ended":
        return
    raise Fail(f"{s.name(t)}: {review_slots.cli(agent) if agent else 'its reviewer'}'s terminal {name} is still open "
               + ("and busy" if labels.get("shepherdr.task") == s.key(t) else "(not one Herdr started for this task)")
               + ", so nothing was started; it waits for your word as before. Try again once it is idle.")


def cmd_review_retry(args):
    """`review-retry <task> --reviewer <cli>`: the person's Try again on a reviewer that waits for them (refused,
    ended without a verdict, couldn't run here). It is `reviewed --go-ahead` with their tap as the words, run as the
    person, and its worker is told to wait for it and record it. Refused from any agent's terminal (overrides.kind):
    Herdr never starts such a reviewer again on its own or on an agent's word."""
    import contextlib
    import io
    from .vision_hold import by_person
    if not by_person(args):
        raise Fail(RETRY_AGENT)
    from .launch import own_path
    agent = review_slots.agent_of(args.reviewer) if getattr(args, "reviewer", None) else None
    with open_store(args, write=False) as s:
        t = s.find(args.id)
        several = review_slots.several(t)
        ref, name = s.ref(t), s.name(t)
    if several and not agent:
        raise Fail(f"{name} has several reviewers: say which one to try again with --reviewer <cli>. Nothing was started.")
    with open_store(args, write=False) as s:
        t = s.find(args.id)
        if not retryable(t, agent if several else None):
            raise Fail(f"{name}: {review_slots.cli(agent) if agent else 'its reviewer'} isn't waiting for your word (as "
                       f"Shepherdr recorded it: {review_slots.recorded(t) or 'no review yet'}), so nothing was started.")
        free_name(s, t, agent if several else None)
    ns = argparse.Namespace(**{**vars(args), "go_ahead": RETRY_WORDS, "reviewer": [agent] if several else None,
                               "json": True, "report": None, "context": None, "answer": None, "pr_body": None,
                               "commit": None, "vision": None, "without": None, "proof": None, "design": None})
    since = now()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):   # its own answer is the worker's; the person gets this command's
        if not cmd_reviewed(ns):
            raise Fail(f"{name}'s reviewer isn't started by Herdr, so there is nothing to try again here.")
    with open_store(args, write=False) as s:
        t = s.find(args.id)
        names = [x.get("name") for x in launches(t) if x.get("go_ahead") == RETRY_WORDS and (x.get("at") or 0) >= since
                 and x.get("state") == "running"]
    if not names:
        try:
            said = json.loads(buf.getvalue() or "{}")
        except ValueError:
            said = {}
        raise Fail(f"{name}: nothing was started"
                   + (f" ({said['failed']})" if said.get("failed") else "") + ". Herdr doesn't try it again on its own.")
    ht, folder = own_path(), shlex.quote(s.loc["folder"])
    note = ("The person tapped Try again on your reviewer's card: Herdr started "
            f"{review_slots.cli(agent) if agent else 'your reviewer'} again ({', '.join(names)}). Wait for it with "
            + ", then ".join(wait_line(n, ht) for n in names)
            + f", then run `{ht} reviewed {ref} --folder {folder}` to record it.")
    with open_store(args) as s:
        t = s.find(args.id)
        t.setdefault("review_retries", []).append({"at": now(), "by": "person", "agent": agent, "started": names})
        del t["review_retries"][:-10]
        s.dirty = True
    told, how = tell(args, note, agent)
    with open_store(args, write=False) as s:
        v = view(s, s.find(args.id))
    say(args, {**v, "started": names, "by": "person", "told": told if how == "sent" else None,
                 **({"held": how} if how != "sent" else {})},
          f"{name}: started {', '.join(names)} again on your word; "
          + (f"told {told}." if how == "sent" else f"answered its question {how[7:]}: its worker gets it with that "
             "answer." if how.startswith("answer:") else "held for its worker until its turn ends or its open question "
             "is answered." if how == "held" else "its worker hears it when it runs."))


def retry_question(t, agent=None):
    """The worker's own open question that the person's Try again answers (dmalis/shepherdr#775): its typed ask about
    its review or that reviewer, not Herdr's own (a landing decision takes --land, a used-up review's takes a round).
    -> its id, or None."""
    from . import wait_record
    a = wait_record.open_ask(t)
    if not a or a.get("by") or a.get("landing") or a.get("id") != answer_first.pending(t):
        return None
    words = " ".join(str(x) for x in (a.get("q"), *(a.get("choices") or [])) if x)
    named = [review_slots.cli(x) for x in ([agent] if agent else []) + list(review_slots.held(t) or {})]
    return a["id"] if review_slots.REVIEW.search(words) or any(n and n.lower() in words.lower() for n in named) else None


def tell(args, note, agent=None):
    """The person's Try again, told to the task's worker. An open question of its about its review is what the tap
    answers: recorded as the person's answer and sent the way every answer goes (asks.cmd_answer), so it is never held
    behind that same question (dmalis/shepherdr#775). -> (its address or None, how): "sent", "answer:<wait id>" (it
    goes with that answer: now, or once its turn ends), "held" (once its turn ends or its open question is answered),
    or "none" (no worker runs, or hc refused it)."""
    import contextlib
    import io
    from . import agent_state
    with open_store(args, write=False) as s:
        wid = retry_question(s.find(args.id), agent)
    if wid:
        from .asks import cmd_answer
        ns = argparse.Namespace(**{**vars(args), "wait": wid, "text": note, "settled": False, "follow_up": None,
                                   "review_more": False, "final_check": None, "land": None, "json": True})
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                cmd_answer(ns)
        except Fail:
            pass   # answered or replaced meanwhile: told as any notice, below
        else:
            try:
                said = json.loads(buf.getvalue() or "{}")
            except ValueError:
                said = {}
            return said.get("to"), f"answer:{wid}"
    with open_store(args) as s:
        t = s.find(args.id)
        live = agent_state.workers(s, t)
        if not live:
            return None, "none"
        from .news import NO_AGENT, hold, send_or_hold
        addr = live[-1]["address"]
        r = "held" if answer_first.hold_behind(s, t, addr, note) else send_or_hold(addr, note)
        if r == NO_AGENT:
            hold(addr, note, "send", task=s.key(t))
            r = "held"
        return addr, r if r in ("sent", "held") else "none"


# ---- ready, show, review-more -----------------------------------------------------------------------------------

def refusal(s, t, wt, base_refusal, carried):
    """Ready's review check for a task this covers: a must-fix verdict of its reviewer on the final commit (or on a
    commit that carries over to it) refuses whatever rounds are left; else Shepherdr's own check (base_refusal), in
    words that say Herdr starts the reviewer."""
    head = t.get("head")
    from .launch import own_path
    ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
    again = f"`{ht} reviewed {ref} --folder {folder}`"
    from . import merge_gate
    review, rounds = review_limits(s, t)
    if not review:
        return base_refusal(s, t, wt)   # Review off (the person's way out): no verdict holds ready, as Shepherdr's own
    used = review_ledger.rounds_used(t)
    # #5: Final check on, all rounds used: the last fix gets one more round before ready takes it
    fc = final_check(s, t)[0] and used >= rounds
    more = review_decide.final_left(t)   # #558: a final check may still run (at most FINAL_MAX)
    if review_decide.covers(s, t, wt, head, carried):
        return None   # #558: the deciding side moved its must-fix to a follow-up on this commit
    if t.get("review_gate") and head and wt and os.path.isdir(wt):
        for r in reversed(records(t)):
            # the same reviewed work at its new commit after Herdr's own rebase (stack.move) keeps its verdict
            mine = {r.get("head")} | review_ledger.moved_reviewed(t, {r.get("head")})
            if head in mine or carried(s, t, wt, {r.get("head")}, head):
                if r.get("final") and r.get("verdict") != "must_fix" and r.get("verdict") != "clear":
                    t["review_out"] = now()   # #5: a final check with no verdict passes nothing: Needs you
                    asked = review_decide.wait(s, t, f"the final check on {r['head'][:7]} gave no verdict line")
                    return FINAL_NO_VERDICT.strip() + review_decide.asked_words(asked)
                if r.get("verdict") == "must_fix":
                    if landing.new(t) and used >= rounds:
                        break   # dmalis/shepherdr#730: the rounds are used: Shepherdr decides its landing (below)
                    if fc and not more:
                        t["review_out"] = now()   # #5, #558: Needs you, never ready, its findings in the one wait
                        asked = review_decide.wait(s, t, (f"the last final check found a must-fix on {r['head'][:7]}"
                                                          if r.get("final") else f"its reviewer found a must-fix on "
                                                          f"{r['head'][:7]} after the final checks"), r.get("text"))
                        return ((FINAL_FOUND_READY if r.get("final") else ALL_USED).format(sha=r["head"][:7])
                                + review_decide.asked_words(asked))
                    then = ("then run {again}: Herdr runs a final check of your fix ({which}; all rounds are used and Final "
                            "check is on)" if fc else "then run {again} while rounds are left (all used: say ready, and "
                            "write in --details that the fix wasn't reviewed again)").format(
                                again=again, which=review_decide.nth(review_decide.finals_used(t) + 1))
                    return (f"Your reviewer found what must be fixed on {r['head'][:7]} (its verdict: must fix), so ready "
                            f"doesn't take that commit. Fix it and commit, {then}. "
                            # #558: a final check left reads the fix; a dispute then waits for the second's verdict
                            + ("Don't ask for a review round." if fc else
                               f"A finding you judge wrong: while rounds are left, run {again[:-1]} --report \"<why>\"` "
                               f"to have it reviewed again with your reasons; else {DISPUTE_USED}."))
                break
    from .review_without import holds
    if holds(t):
        return None   # dmalis/shepherdr#548: the person said to hand it in without review, after a refused reviewer
    from .review_slots import waived_on
    if waived_on(s, t, wt, head, carried):
        return None   # dmalis/shepherdr#730: the person said to go on without one reviewer: their word, its merge theirs
    why = base_refusal(s, t, wt)
    if not why and landing.new(t):
        if t.get("start") and merge_gate.in_base(s, t):
            return None
        # dmalis/shepherdr#730: the rounds are used and review isn't fully green: by When review isn't fully green;
        # with rounds left, only a ban-risk flag its Assistant decides (Ban risk: My Assistant decides)
        return landing.at_ready(s, t, head, carried, rounds_left=used < rounds)
    if not why:
        if not (fc and t.get("review_gate") and head and wt and os.path.isdir(wt)) or (t.get("start") and merge_gate.in_base(s, t)):
            return None
        if passed_for(s, t, wt, head, carried):
            return None   # the last round (or the final check) passed on this very commit
    rnd = review_slots.current(t)
    if rnd:
        # #730: a round of several reviewers isn't recorded until every one has its outcome
        return (f"Review is on and your final commit {(head or '')[:7]} has no round recorded yet. "
                + review_slots.status_words(s, t, rnd, again, ht))
    row = running(t)
    if row:
        return (f"Review is on and your final commit {(head or '')[:7]} has no round recorded yet. Your reviewer "
                f"{row.get('name')} was started on {row['sha'][:7]}: wait for it ({wait_line(row.get('name'), ht)}), "
                f"then run {again} to record its findings, then ready again.")
    if not why:
        if more:
            return (f"All {rounds} review rounds are used and Final check is on, so your last fix {head[:7]} gets one more "
                    f"review before ready takes it (final check {review_decide.nth(review_decide.finals_used(t) + 1)}). Run "
                    f"{again}: Herdr starts your reviewer on it (only what changed since the last round); wait for it, then "
                    "run reviewed again to record its findings, then ready.")
        t["review_out"] = now()   # #5: changed after the final check: Needs you
        asked = review_decide.wait(s, t, f"commit {head[:7]} changed after the last final check, unreviewed")
        return (FINAL_SPENT.format(name=s.name(t), rounds=rounds, sha=finals(t)[-1]["head"][:7])
                + review_decide.asked_words(asked))
    return (f"Review is on and your final commit {(head or '')[:7]} isn't reviewed. Run {again}: Herdr starts your reviewer "
            f"on it; wait for it, then run reviewed again to record its findings, then ready. {rounds - used} of "
            f"{rounds} rounds left.")


# #5, #558: the final check's words to its worker (reviewed, ready). Once the final checks are used, the task waits for
# whoever decides for it (review_decide.wait); asked_words says so, with the wait's id
# #558: a must-fix the worker judges wrong once the rounds are used is for whoever decides, never a round it asks for
DISPUTE_USED = ("all rounds are used, so say why in a line of your own, set your status line to \"Must-fix disputed\" and "
                "end your turn: whoever decides for the task reads it and adds a round or moves it to a follow-up issue. "
                "Don't ask for a round yourself")
# Feedback e5066f7a42: a must-fix in the last round, no final check: what its worker does next
NO_ROUNDS_LEFT = ("\n\nNo review rounds are left ({rounds} of {rounds} used): fix what must be fixed on {sha}, commit, and "
                  "say ready, writing in --details that the last fix wasn't reviewed again. Don't run reviewed again.{then}")
ANSWER_WORDS = ("\n\nWhen you start the next round, say what you changed for each finding: {again} --answer \"<each "
                "finding: what you changed, or why not>\"`. Its reviewer reads your words beside that round's findings.")
FINAL_FOUND_AGAIN = ("\n\nThe final check found what must be fixed: fix it and commit, then run {again}: Herdr checks your "
                     "fix once more the same way, only what changed (final check {which}). Don't ask for a review round.")
FINAL_NEWER_AGAIN = ("\n\nYour branch moved on to {tip} while the final check read this commit: run {{again}}: Herdr checks "
                     "what changed the same way (final check {{which}}).")
FINAL_FOUND = ("\n\nThe last final check found what must be fixed, and all rounds are used: fix it and commit, then set "
               "your status line to \"Final check found a must-fix\" and end your turn.")
FINAL_NO_VERDICT = ("\n\nThe final check ended with no verdict line, so it passes nothing, and all rounds are used. Set "
                    "your status line to \"Final check gave no verdict\" and end your turn.")
FINAL_NEWER = ("\n\nYour branch moved on to {tip} while the last final check read this commit, and all rounds are used: set "
               "your status line to \"Changed after the final check\" and end your turn.")
FINAL_FOUND_READY = ("The last final check found what must be fixed on {sha}, so ready doesn't take it, and all rounds and "
                     "final checks are used. Fix it and commit, set your status line to \"Final check found a must-fix\" and "
                     "end your turn.")
ALL_USED = ("Your reviewer found what must be fixed on {sha}, and all rounds and final checks are used, so ready doesn't "
            "take it. Fix it and commit, set your status line to \"Review found a must-fix\" and end your turn.")
FINAL_SPENT = ("All {rounds} review rounds of {name} and its final checks (the last on {sha}) are used, and your final "
               "commit isn't one they passed: no more review on its own. Set your status line to \"Changed after the "
               "final check\" and end your turn.")


def line_asked(s, t):
    """The line a code round's prompt asks for, kept on its launch row: Ask me first (dmalis/shepherdr#730; none when
    there is nothing on it: Ban risk off and no items of the person's, #801), or an older task's risk line (#266)."""
    from .landing import covers, items_all
    if covers(t):
        # #1173: its prompt asks for ban risk's explicit form (landing.prompt_words), so its line is read for it
        return {"ask_first_line": True, landing_explicit(): True} if items_all(s, t) else {}
    return {"risk_line": True}


def landing_parse(words, explicit=False):
    from .landing import parse
    return parse(words, explicit)


def landing_explicit():
    from .landing import EXPLICIT
    return EXPLICIT


def risk_words(rec, s=None, t=None):
    """#266: what reviewed says of a record's risk line (#730: its Ask me first line; a ban-risk item named while Ban
    risk is off is said as holding nothing, as landing.person_hold reads it: #801)."""
    if "ask_first" in rec:
        a = rec["ask_first"]
        if a is None:
            return (" It gave no Ask me first line (right above its verdict), which counts as touching what the person "
                    "asked to see first: an automatic merge waits for the person.")
        if a and t is not None:
            # whose each item is (landing.whose): the person's own (or ban risk under Ask me) waits for them; ban risk
            # under My Assistant decides and words the list doesn't hold are its Assistant's; ban risk under Off holds
            # nothing, said so (#801)
            mine, off = landing.holding(s, t, a), landing.dropped(s, t, a)
            note = f" Ban risk is off, so {'; '.join(off)} holds nothing." if off else ""
            if mine:
                return " Ask me first: " + "; ".join(a) + ": an automatic merge waits for the person." + note
            if landing.new(t) and len(off) < len(a):
                return (" Ask me first: " + "; ".join(a) + ": none of it is the person's own, so your Assistant "
                        "decides its landing, not the person." + note)
            if off:
                return " Ask me first: " + "; ".join(a) + ": Ban risk is off, so it holds nothing."
        return (" Ask me first: " + "; ".join(a) + ": an automatic merge waits for the person.") if a else \
            " Ask me first: none."
    if "risk" not in rec:
        return ""
    r = rec["risk"]
    if not isinstance(r, dict):
        return (" It gave no risk line (Risky change: yes or no, right above its verdict), which counts as risky: an automatic "
                "merge waits for the person.")
    if r.get("risky"):
        return " Risky change: yes" + (f" ({r['why']})" if r.get("why") else "") + ": an automatic merge waits for the person."
    return " Risky change: no."


def more_words(s, t, rounds):
    """What review-more tells a task this covers (its agent runs reviewed, never starts a reviewer itself)."""
    from .launch import own_path
    return (f"Your Assistant added one review round to {s.name(t)}: {rounds + 1} in all. Run `{own_path()} reviewed "
            f"{s.ref(t)} --folder {shlex.quote(s.loc['folder'])}`: Herdr starts your reviewer on your final commit (what "
            "changed since the last reviewed commit, with that round's findings); wait for it, run reviewed again to record "
            "its findings, then run ready again. A must-fix you judge wrong, on a commit already reviewed: add "
            "`--report \"<why>\"` to have it reviewed again with your reasons.")


def show_lines(t):
    """What `shepherdr-task show` adds: the newest launch (#255) and the newest record's commit and verdict."""
    out = []
    row = (launches(t) or [None])[-1]
    if row:
        out.append(f"reviewer launch {row.get('id')} ({row.get('state')}" + (f": {WHY.get(row['why'], row['why'])}" if row.get("why")
                   else "") + (", maybe refused by its provider" if row.get("refused") else "")
                   + f"): {row.get('name')} on commit {(row.get('sha') or '')[:7]}, started as: {shown_command(row)}")
    rec = (records(t) or [None])[-1]
    if rec:
        out.append(f"reviewer's own record ({(rec.get('head') or '')[:7]}" + (", the final check" if rec.get("final") else "")
                   + f"): verdict {verdict_word(rec)}" + (f"; risky change: {risk_short(rec['risk'])}" if "risk" in rec else ""))
    from .review_slots import show_lines as slot_lines
    out += slot_lines(t)   # #730: each reviewer of a round, on its own
    from .review_continue import words as continued_words   # dmalis/shepherdr#1149: which rounds continued, which didn't
    out += [f"round {r.get('round') or '?'} ({str(r.get('head') or '')[:7]}): {w}" for r in records(t) if (w := continued_words(r))]
    if t.get("risk_held"):
        out.append(f"merge on its own held: {t['risk_held'].get('why')}")
    if finals(t):
        out.append(f"final checks: {len(finals(t))} of {review_decide.FINAL_MAX} used")   # #558
    if review_decide.note(t):
        out.append(review_decide.note(t))   # #558: a must-fix moved to a follow-up
    from .review_without import note
    if note(t):
        out.append(note(t))   # dmalis/shepherdr#548
    design = next((r for r in reversed(t.get("design_reviews") or []) if isinstance(r, dict)), None)
    if design:
        out.append(f"design round ({design.get('file') or 'its design'}): verdict {verdict_word(design)}")
    return out


def risk_short(r):
    if not isinstance(r, dict):
        return "no line given (counts as yes)"
    return ("yes" + (f", {r['why']}" if r.get("why") else "")) if r.get("risky") else "no"
