"""A design round before building (feedback c9ffcc8272, from "A4").

An Assistant's brief for a delicate change asks its worker to have the design reviewed before it builds. There was no
shepherdr-task step for it: workers started the reviewer by hand, the invisible way or without its sandbox, and waited
with a bare `hc wait`, which can end at its startup. `shepherdr-task reviewed <task> --design <file>` now starts the
task's configured reviewer the visible way (review_records.start: the brief's own Reviewer command, `hc run --bg` as
the worker's child, its own launch id), on a copy of the design file, as `<its key>-review-design`; `wait-for` waits on
it; the same command again records its own answer and verdict from its session log, as a design round
(`t["design_reviews"]`). A design round is never one of the task's review rounds (rounds_used reads `t["reviews"]`)
and holds nothing at ready: what it finds shapes the build, whose own rounds review the code.

One look per version of the design (its hash): the same file again says what it found. At most ROUNDS design rounds a
task, so a loop never runs up the person's plan; past them, the worker asks the person. Nothing here types into a
reviewer or answers its screens; a reviewer that ends in an error is started again only on the person's word
(docs/agents-and-terms.md, "A reviewer its provider refused")."""

import hashlib
import os
import shlex

from .base import Fail, git
from .wait_words import wait_line  # #584: the one wait, in the same words everywhere
from .store import open_store
from .output import say, view

DESIGN_MAX = 60000   # characters of a design its reviewer is given
ROUNDS = 3           # design rounds a task may have
KEEP = 10            # design records kept on the task


def records(t):
    return [r for r in t.get("design_reviews") or [] if isinstance(r, dict)]


def prompt_for(s, t, wt, sha, launch, design, issues=None):
    """The design reviewer's prompt: the launch line first (its log is found by it), the brief, the design's copy, the
    code at sha to read it against, what its sandbox can't fetch (#543) and the verdict contract."""
    from .settings import template_file
    from .review_records import BRIEF_MAX, cut, must_words
    path = design[0]
    parts = [f"Review {launch} of {s.name(t)} at commit {sha}.",
             "You review a design with fresh eyes, read-only, before its worker builds it: a design round, not one of the "
             f"task's review rounds. Your instructions are in {template_file('reviewer')}: read them first; "
             f"here you review a plan, not a diff, with the same levels. Must fix: {must_words(s, t)}.",
             "The brief, word for word:\n" + cut((t.get("prompt") or "").strip() or t.get("title") or "", BRIEF_MAX),
             f"The design, as its worker wrote it: {path} (a copy Herdr made for this round; read it whole). The code it "
             f"would change is commit {sha} in {wt}: read it by its sha (`git -C {wt} show {sha}:<path>`), never the working "
             f"files. To run something, unpack that commit into a new folder of your own temp folder first "
             f"(`git -C {wt} archive {sha} | tar -x -C <it>`)."]
    if issues:
        parts.append(issues)
    from .vision import reviewer_part   # dmalis/shepherdr#581: the project vision its worker got
    seen = reviewer_part(s, t, design=True)
    if seen:
        parts.append(seen)
    parts.append("Check the plan against the brief, its issues and the repo's own rules (its AGENTS.md and the docs it "
                 "points to): what in it would break or lose people's work, miss or misread what was asked, add what "
                 "wasn't asked, or be much harder than a simpler way, and what it leaves undecided that the build needs. "
                 "Your findings are your last message: must-fix apart from follow-up, each with why and its level. End that "
                 "message with one line of its own, last: the word Verdict and a colon, then must fix when any finding is "
                 "at or above the Must fix level, else nothing to fix. Herdr records that message as this design round, "
                 "word for word.")
    return "\n\n".join(parts)


def read_design(path):
    """(text, hash) of the design file; Fail when it can't be read or says nothing."""
    try:
        with open(path, errors="replace") as f:
            text = f.read(DESIGN_MAX + 1)
    except OSError as e:
        raise Fail(f"Herdr couldn't read the design {path}: {e.strerror or e}. Write it in a file first.")
    if not text.strip():
        raise Fail(f"The design {path} is empty: write it first.")
    if len(text) > DESIGN_MAX:
        text = text[:DESIGN_MAX] + "\n(cut)"
    return text, hashlib.sha256(text.encode()).hexdigest()


def copy_of(t, text, h, path):
    """A copy of the design in the task's temp folder (what this round reads, whatever its worker changes after); the
    file itself when there is no temp folder."""
    tmp = t.get("tmp")
    if not tmp or not os.path.isdir(tmp):
        return os.path.abspath(path)
    copy = os.path.join(tmp, f"review-design-{h[:12]}.md")
    try:
        with open(copy, "w") as f:
            f.write(text)
    except OSError:
        return os.path.abspath(path)
    return copy


def cmd(args):
    """`reviewed <task> --design <file>`: starts the design reviewer, says it is still at work, or records its answer."""
    from . import review_records as rr
    from .agents import STATUSES
    from .launch import own_path
    with open_store(args) as s:
        t = s.find(args.id)
        if not rr.on(t):
            raise Fail(f"--design is only for a task whose brief says Herdr starts its reviewer (a worktree task with "
                       f"reviewer records); {s.name(t)} isn't one: ask your Assistant.")
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}).")
        ht, ref, folder = own_path(), s.ref(t), shlex.quote(s.loc["folder"])
        again = f"`{ht} reviewed {ref} --folder {folder} --design {shlex.quote(args.design)}`"
        wt = t.get("worktree")
        if not wt or not os.path.isdir(wt):
            raise Fail(f"{s.name(t)}'s worktree isn't here, so there is no code to read the design against.")
        out = {"design": True}
        row = rr.running(t, design=True)
        if row:
            rec, why, k = rr.collect(s, t, row, getattr(args, "report", None))
            name = row.get("name")
            if rec:
                rec.pop("round", None)
                rec.update(file=os.path.basename(row.get("design_file") or ""), hash=row.get("design_hash"), design=True)
                t.setdefault("design_reviews", []).append(rec)
                del t["design_reviews"][:-KEEP]
                if hasattr(s, "save"):
                    s.save()   # kept before its reviewer is ended
                ended = rr.end(row, k)
                how = {"ended": f"{name} ended", "gone": f"{name} had ended",
                       "left": f"{name} left running: it is at work on a later turn, so it wasn't interrupted; end it once "
                               f"it rests (`hc kill {name}`)"}[ended]
                text = (f"{s.name(t)}: design round {len(records(t))} recorded, from your reviewer's own log ({how}). It "
                        f"uses none of your review rounds. Its verdict: {rr.verdict_word(rec)}. Take what it found into the "
                        "design and build it; your code still gets its own review rounds. A finding you judge wrong: say "
                        f"why in your summary, or ask the person.\n\nIts own words, as recorded:\n{rec['text']}")
                out.update(recorded=True, verdict=rec.get("verdict"))
            elif why == "waiting":
                text = (f"{s.name(t)}: your design reviewer {name} hasn't finished its answer yet. Wait for it with "
                        f"{wait_line(name, ht)}, then run {again} again. If it waits on a start screen "
                        "(trust, hooks, imports or sign-in), that screen is the person's to answer: tell them, and never "
                        "press keys in it yourself.")
                out.update(waiting=name)
            elif why == "an error":
                row["refused"] = True
                text = (f"{s.name(t)}: your design reviewer {name} ended without its findings: {rr.WHY[why]}, which can be "
                        "its provider refusing it. Don't start it again and don't review with the other CLI: ask the person "
                        f"with your question tool. Once they say to try again, they run {again[:-1]} --go-ahead \"<their "
                        f"own words>\"`{rr.THEMSELVES}; else build without the design round, and say so in your summary.")
                out.update(failed=why, refused=True)
            else:
                text = (f"{s.name(t)}: your design reviewer {name} ended without its findings: {rr.WHY.get(why, why)}. Run "
                        f"{again} to start it once more; if that one fails too, ask the person with your question tool.")
                out.update(failed=why)
        else:
            text_, h = read_design(args.design)
            done = next((r for r in reversed(records(t)) if r.get("hash") == h), None)
            last = next((x for x in reversed(rr.launches(t)) if x.get("design")), None)
            # #578: the person's go-ahead, as in a code round: words of their own, only after a refused start
            refused_last = bool(last and last.get("state") == "failed" and last.get("why") == "an error")
            go_ahead = " ".join(str(getattr(args, "go_ahead", None) or "").split())
            if getattr(args, "go_ahead", None) is not None and not refused_last:
                raise Fail(f"--go-ahead is only for after a design reviewer that ended in an error (maybe its provider "
                           f"refusing it), with the person's own words to try again: run {again}.")
            if done:
                text = (f"{s.name(t)}: your reviewer already reviewed this design (the same text); its verdict: "
                        f"{rr.verdict_word(done)}. Change the design for another look, or build it.")
                out.update(already=True, verdict=done.get("verdict"))
            elif refused_last and not go_ahead:
                # a dispute's --report is never the person's go-ahead (#578): only --go-ahead starts it again
                raise Fail(f"{s.name(t)}: your design reviewer's last start ended in an error, which can be its provider "
                           "refusing it, so Herdr doesn't start it again on its own. Ask the person with your question tool; "
                           f"once they say to try again, they run {again[:-1]} --go-ahead \"<their own words>\"`"
                           f"{rr.THEMSELVES}.")
            elif len(records(t)) >= ROUNDS:
                raise Fail(f"{s.name(t)} has had its {ROUNDS} design rounds: build it, or ask the person with your question "
                           "tool for another look.")
            else:
                ok, head, _ = git(wt, "rev-parse", "HEAD")
                if not ok or not head:
                    raise Fail(f"Herdr couldn't read the newest commit in {wt}.")
                row = rr.start(s, t, wt, head, None, None, design=(copy_of(t, text_, h, args.design), text_, h, os.path.abspath(args.design)))
                row["design_path"] = os.path.abspath(args.design)   # #544: a worker that takes over is told it
                if go_ahead:
                    row["go_ahead"] = go_ahead   # the person's words it was started again on, whole (#598)
                text = (f"{s.name(t)}: started your design reviewer {row['name']} on {args.design} (a design round: it "
                        f"uses none of your review rounds; not recorded yet). Wait for it with {wait_line(row['name'], ht)}, "
                        f"then run {again} again: Herdr records its own findings and verdict.")
                out.update(started=row["name"], launch=row["id"], head=head)
        v = view(s, t)
    say(args, {**v, **out}, text)
    return True
