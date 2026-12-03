"""The Review ledger: the rounds of review a task has, what each covers, and the commands that record them."""

import os
import shlex
import subprocess
from collections import namedtuple
from enum import Enum

from . import pr_body_file, review_rebase
from .agent_state import workers
from .agents import STATUSES
from .base import Fail, git, guard, now, own_core_check
from .delivery import tell
from .github import remote_of
from .launch import caller_labels, own_path, worktree_list
from .merge_gate import in_base
from .output import say, view
from .settings import review_limits, settings_for
from .store import open_store


REVIEWED = ("report", "pass", "changes")  # a recorded review round (report: the agent's own reviewed)


# ---- layer 8: the ledger's read and its one writer (docs/specs/layers/8-the-review-ledger.md) ---------------------
# ledger(s, t, head) is one pure read of what review says of a commit; record(t, rnd) is the only writer of
# t["reviews"] (test_repo's ReviewLedgerGuard). The callers still read today's functions below; they move onto
# ledger() in this layer's next part, one caller per change.

class Kind(str, Enum):
    CODE = "code"
    ARTIFACT = "artifact"
    FINAL = "final"


class Outcome(str, Enum):
    PASSED = "passed"
    MUST_FIX = "must_fix"
    COULD_NOT_RUN = "could_not_run"
    NO_VERDICT = "no_verdict"
    REPORTED = "reported"


class Covers(str, Enum):
    OFF = "off"
    PASSED = "passed"
    MUST_FIX = "must_fix"
    UNREVIEWED = "unreviewed"


class When(str, Enum):
    """Review timing (tasks.review_timing and its by-risk rows)."""
    BEFORE_MERGE = "before_merge"
    AFTER_MERGE = "after_merge"
    OFF = "off"


class Risk(str, Enum):
    """The contract's review result (its generated Risk; a test keeps them equal). Not imported: a file that imports
    the generated module is held to its enums everywhere, and this one still reads older records' words."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class MustFix(str, Enum):
    """The Must fix level a round ran under (settings.LEVELS, the contract's Level)."""
    BLOCKER = "blocker"
    MAJOR = "major"
    MINOR = "minor"


COUNTED = (Outcome.PASSED, Outcome.MUST_FIX, Outcome.REPORTED)   # rounds by facts (#832): what spends a round
PASSES = (Outcome.PASSED, Outcome.REPORTED)
LEGACY = {"pass": Outcome.PASSED, "changes": Outcome.MUST_FIX}   # `review --pass` / `--changes`, the oldest kind
FAILED = "failed"   # a launch row's state (review_records) when no reviewer judged it

Ledger = namedtuple("Ledger", "on allowed used left covers_head reviewers record launch_live risk timing")
Allowed = namedtuple("Allowed", "n on_by rounds_by grants")
Used = namedtuple("Used", "code artifact final no_verdict could_not_run")
Timing = namedtuple("Timing", "value risk source")
Round = namedtuple("Round", "kind outcome head artifact must_fix slots risk timing at waived")
Slot = namedtuple("Slot", "slot agent outcome lens findings why")


def _word(enum, v):
    try:
        return enum(v)
    except ValueError:
        return None


def kind_of(rec):
    own = _word(Kind, rec.get("kind"))
    if own:
        return own
    return Kind.FINAL if rec.get("final") else Kind.ARTIFACT if rec.get("no_commit") else Kind.CODE


def outcome_of(rec):
    """passed, must_fix, could_not_run, no_verdict, or reported (a worker's own `reviewed --report`, no reviewer log:
    its word passes it, as before this layer). A reviewer's record with no verdict line is no result (#832)."""
    own = _word(Outcome, rec.get("outcome")) or LEGACY.get(rec.get("result"))
    if own:
        return own
    v = rec.get("verdict")
    if v == "must_fix":
        return Outcome.MUST_FIX
    if v == "clear":
        return Outcome.PASSED
    return Outcome.NO_VERDICT if rec.get("launch") else Outcome.REPORTED


def risk_of(rec):
    """The contract's low, medium or high, or None: omitted is never low. Today's "Risky change: yes / no" reads high
    / medium (a no is no claim of low risk)."""
    v = (rec or {}).get("risk")
    if isinstance(v, str):
        return _word(Risk, v)
    if isinstance(v, dict) and isinstance(v.get("risky"), bool):
        return Risk.HIGH if v["risky"] else Risk.MEDIUM
    return None


def round_of(rec):
    """One stored record, typed. Its words stay on the record itself."""
    slots = [Slot(x.get("slot"), x.get("agent"), x.get("outcome"), x.get("lens"),
                  x["findings"] if isinstance(x.get("findings"), list) else [], x.get("why"))
             for x in rec.get("slots") or [] if isinstance(x, dict)]
    return Round(kind_of(rec), outcome_of(rec), rec.get("head"), rec.get("artifact"), rec.get("must_fix"), slots,
                 risk_of(rec), rec.get("timing"), rec.get("at"), rec.get("waived"))


def speaks(s, t, wt, rec_head, head, carried=None):
    """Does a round on rec_head speak for head: on it, Herdr's own restack of it, or one that carries over to it."""
    if not rec_head or not head:
        return False
    if rec_head == head or head in moved_reviewed(t, {rec_head}):
        return True
    return bool(wt) and os.path.isdir(wt) and bool((carried or carried_over)(s, t, wt, {rec_head}, head))


def launch_live(t):
    """A reviewer launch is running now: one reviewer's, or a slot of an open round (its terminal's own state is
    Agent state's; this reads the launch rows the task keeps)."""
    from . import review_records, review_slots
    if review_records.running_all(t):
        return True
    rnd = review_slots.current(t)
    return bool(rnd) and any(isinstance(x, dict) and x.get("state") == "running" for x in rnd.get("slots") or [])


def _could_not_run(t):
    """This run's attempts no reviewer judged (refused by its provider, a failed start, its sandbox): one per commit
    and reviewer, as a re-send is the same attempt."""
    from .review_records import launches
    since = t.get("started") or 0
    return len({(x.get("sha"), x.get("agent")) for x in launches(t)
                if x.get("state") == FAILED and not x.get("design") and (x.get("at") or 0) >= since})


def _rows(s, t):
    from .settings import task_settings
    return {x["label"]: x for x in task_settings(s, t)}


def _timing(s, t, on, risk, settings=None):
    if not on:
        return Timing(When.OFF, risk, "review")
    from . import effective_settings as E
    r = settings or E.read()
    subject = E.Repo(s.loc["folder"], t.get("space"))
    if risk:
        own = _word(When, E.effective(r, subject, f"tasks.review_timing_{risk.value}").value)
        if own:
            return Timing(own, risk, "risk")
    return Timing(_word(When, E.effective(r, subject, "tasks.review_timing").value) or When.BEFORE_MERGE, risk, "timing")


def ledger(s, t, head, carried=None, settings=None):
    """What review says of head, and of the task's rounds: one read, writing nothing. settings: effective_settings'
    read(), captured once (read now when omitted)."""
    from . import review_decide, review_records, review_slots
    from .overrides import grants
    rows = _rows(s, t)
    rev, rr = rows.get("Review") or {}, rows.get("Review rounds") or {}
    on = bool(review_records.on(t) and rev.get("value"))
    n = int(rr.get("value") or 0) if rev.get("value") else 0
    allowed = Allowed(n, rev.get("by"), rr.get("by"), grants(t))
    recs = [r for r in t.get("reviews") or [] if isinstance(r, dict) and r.get("result") in REVIEWED]
    typed = [(r, round_of(r)) for r in recs]
    code = sum(1 for _, x in typed if x.kind is Kind.CODE and x.outcome in COUNTED)
    used = Used(code, sum(1 for _, x in typed if x.kind is Kind.ARTIFACT), sum(1 for _, x in typed if x.kind is Kind.FINAL),
                sum(1 for _, x in typed if x.kind is Kind.CODE and x.outcome is Outcome.NO_VERDICT), _could_not_run(t))
    wt = t.get("worktree")
    this_run = [(r, round_of(r)) for r in rounds_this_run(t)]
    speaking = [(r, x) for r, x in this_run if speaks(s, t, wt, r.get("head"), head, carried)]
    rec = speaking[-1][1] if speaking else None
    if not on:
        covers = Covers.OFF
    elif review_decide.covers(s, t, wt, head, carried):
        covers = Covers.PASSED   # a must-fix the deciding side moved to a follow-up on head (#558)
    else:
        passes = {r["head"] for r, x in this_run if r.get("head") and x.outcome in PASSES and not r.get("waived")}
        judged = [x for _, x in speaking if x.outcome in COUNTED]
        if passes and head and (head in passes or head in moved_reviewed(t, passes) or (
                bool(wt) and os.path.isdir(wt) and bool((carried or carried_over)(s, t, wt, passes, head)))):
            covers = Covers.PASSED
        else:
            covers = Covers.MUST_FIX if judged and judged[-1].outcome is Outcome.MUST_FIX else Covers.UNREVIEWED
    risk = rec.risk if rec else None
    return Ledger(on, allowed, used, max(0, n - code), covers, review_slots.reviewers(t), rec, launch_live(t), risk,
                  _timing(s, t, bool(rev.get("value")), risk, settings))


def record(t, rnd, s=None):
    """The only writer of a task's rounds: checks the typed fields, stamps the round's kind (and, given s, the Must fix
    level and the Review timing it ran under), and appends it. A word outside its set writes nothing."""
    for field, words in (("kind", Kind), ("outcome", Outcome), ("timing", When), ("must_fix", MustFix)):
        if rnd.get(field) is not None and _word(words, rnd[field]) is None:
            raise ValueError(f"A review round's {field} is one of {', '.join(w.value for w in words)}, not {rnd[field]!r}.")
    risk = rnd.get("risk")
    if risk is not None and not (_word(Risk, risk) if isinstance(risk, str) else isinstance(risk, dict)):
        raise ValueError(f"A review round's risk is one of {', '.join(w.value for w in Risk)}, not {risk!r}.")
    rnd["kind"] = kind_of(rnd).value   # kept as plain JSON words
    if s is not None:
        rows = _rows(s, t)
        must = _word(MustFix, (rows.get("Must fix") or {}).get("value"))
        if must:
            rnd.setdefault("must_fix", must.value)
        rnd.setdefault("timing", _timing(s, t, bool((rows.get("Review") or {}).get("value")), risk_of(rnd)).value.value)
    t.setdefault("reviews", []).append(rnd)
    return rnd


def rounds_used(t):
    # dmalis/shepherdr#423: a round on an artifact (a task with no commit of its own, research_review.py) is no round of
    # its code: it neither spends its rounds nor clears ready for commits made after it
    # dmalis/shepherdr#5: the final check (review_records.py) is one more record, never one of its rounds
    return sum(1 for r in t.get("reviews") or [] if r.get("result") in REVIEWED and not r.get("no_commit") and not r.get("final"))


def artifact_rounds(t):
    return sum(1 for r in t.get("reviews") or [] if r.get("result") in REVIEWED and r.get("no_commit"))


def review_refusal(s, t, wt):
    """Why ready is refused for review (as Shepherdr's: `ready` waits for a review of the final
    commit), or None. Only tasks whose brief taught `reviewed` (review_gate) and whose Settings
    block says Review: on. A worktree task's final commit must be one a round was recorded on; a
    task in the folder itself needs a round recorded since it started. #1557: once all its rounds are used, ready takes
    the final commit unreviewed (the fix of the last findings): the number of rounds is what the person asked for, and
    its agent says on the card that the last fix wasn't reviewed again. Only the person adds a round (review-more)."""
    on, rounds = review_limits(s, t)
    if not on or not t.get("review_gate"):
        return None
    if wt and t.get("start") and in_base(s, t):
        return None  # no commits of its own: nothing to review (nothing to merge)
    if not wt and t.get("folder_start") and unchanged_folder(s, t):
        return None  # in the folder itself, and it changed nothing (#744: a run that only reads)
    if rounds_used(t) >= rounds:
        return None  # #1557: all rounds used: ready takes it, the last fix unreviewed (its agent says so on the card)
    if wt and not os.path.isdir(wt):
        return None  # dmalis/shepherdr#388: its worktree is gone: ready says that (cmd_ready), never "isn't reviewed"
    revs = rounds_this_run(t)
    head = t.get("head") if wt else None
    if (any(r.get("head") == head for r in revs) if wt else bool(revs)):
        return None
    heads = {r.get("head") for r in revs if r.get("head")}
    if wt and head and head in moved_reviewed(t, heads):
        return None  # dmalis/shepherdr#388: Herdr's own rebase of a reviewed commit onto a new base (stack.move)
    if wt and head and carried_over(s, t, wt, heads, head):
        return None
    ref, ht, folder = s.ref(t), own_path(), shlex.quote(s.loc["folder"])
    what = f"your final commit {head[:7]}" if head else "this task's work"
    seen = sorted({r["head"][:7] for r in revs if r.get("head")}) if wt else []
    if seen:
        what += f" (rounds are recorded on {', '.join(seen)})"
    # #1116: a round after an earlier one reviews what changed since the newest reviewed commit still on this branch,
    # never the whole task again (its reviewer found fresh nits in code it had passed)
    last = next((r["head"] for r in reversed(revs) if wt and r.get("head")
                 and git(wt, "merge-base", "--is-ancestor", r["head"], head or "HEAD")[0]), None)
    # dmalis/shepherdr#398: the newest round's commit rebased away (onto the base, as Herdr asked): its range-diff
    delta = review_rebase.since_words(s, t, wt, revs, head) or ((
        f" Since round on {last[:7]}, have only what changed reviewed (git diff {last[:7]}..HEAD, and any merge's "
        "conflict resolutions), with that round's findings.") if last else "")
    # dmalis/shepherdr#388: the round is recorded right after the review, on the commit the reviewer read, never after
    # a fix (a plain `reviewed` then would stamp the unseen fix as reviewed)
    return (f"Review is on and {what} isn't reviewed.{checked_words(wt, head, revs)} Have your HEAD reviewed as your brief "
            f"says and record the round right after the review, before you commit any fix: `{ht} reviewed {ref} --folder "
            f"{folder} --report \"<findings, a line>\"` (it records your HEAD, the commit the reviewer read; committed since? "
            f"add `--commit <the commit the reviewer read>`). Then fix what must be fixed and run ready again.{delta} "
            f"{rounds - rounds_used(t)} of {rounds} rounds left.")


def moved_reviewed(t, heads):
    """dmalis/shepherdr#388: the commits Herdr's own rebases (stack.move: its base task merged) made from a reviewed
    commit, along a chain of moves: the same reviewed work on a new base, its review kept."""
    got, moves = set(heads), [m for m in t.get("moved_heads") or [] if isinstance(m, dict)]
    for m in moves:
        if m.get("from") in got and m.get("to"):
            got.add(m["to"])
    return got - set(heads)


def checked_words(wt, head, revs):
    """dmalis/shepherdr#388: what ready checked and what it found, for its refusal: the commit it expected a round on
    (HEAD, and where), and the commit the newest round is on (how far behind HEAD, or off its branch)."""
    if not wt:
        return ""
    if not head:
        return f" Ready couldn't tell which commit is your HEAD in {wt}, so no round counts."
    on = f" Ready checked your HEAD, {head[:7]} in {wt}"
    last = next((r for r in reversed(revs) if r.get("head")), None)
    if not last:
        return on + ": no round is recorded yet."
    ok, n, _ = git(wt, "rev-list", "--count", f"{last['head']}..{head}")
    behind = git(wt, "merge-base", "--is-ancestor", last["head"], head)[0]
    how = (f", {n} commit{'' if n == '1' else 's'} before it" if behind and ok and n.isdigit()
           else ", not on this branch any more (rebased or reset since)" if not behind else "")
    return on + f": the newest round (round {last.get('round', len(revs))}) is on {last['head'][:7]}{how}."


def work_tree(s, t, folder=None):
    """#1443: where a task's work is, and the ref of its newest commit there: (path, ref). A worktree task's own
    worktree; else the worktree its branch is checked out in (or the branch itself, checked out nowhere); else, for a
    task in the folder itself, the worktree of this repo the caller works in (its --folder or current folder: a worker
    that made its own worktree and branch), else the folder. (None, None) outside a git repo."""
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if wt and os.path.isdir(wt):
        return wt, "HEAD"
    if s.loc["kind"] != "repo":
        return None, None
    main = s.loc["folder"]
    trees = worktree_list(main)
    br = t.get("branch") if t.get("mode") == "worktree" else None
    if br:
        tree = next((w for w in trees if w["branch"] == br), None)
        if tree:
            return tree["path"], "HEAD"
        if git(main, "show-ref", "--verify", "--quiet", f"refs/heads/{br}")[0]:
            return main, f"refs/heads/{br}"
    if not br:
        others = [os.path.realpath(w["path"]) for w in trees if os.path.realpath(w["path"]) != os.path.realpath(main)]
        for p in (folder, os.getcwd()):
            if not p:
                continue
            p = os.path.realpath(os.path.expanduser(p))
            inside = [w for w in others if p == w or p.startswith(w.rstrip(os.sep) + os.sep)]
            if inside:
                return max(inside, key=len), "HEAD"
    return main, "HEAD"


def work_words(s, where, ref):
    """The branch (or commit) a work_tree is on, and where, for what reviewed says."""
    if ref != "HEAD":
        return f"{ref[len('refs/heads/'):] if ref.startswith('refs/heads/') else ref}, not checked out"
    ok, br, _ = git(where, "symbolic-ref", "--quiet", "--short", "HEAD")
    on = br if ok else f"a detached commit ({git(where, 'rev-parse', '--short', 'HEAD')[1]})"
    return on if where == s.loc["folder"] else f"{on} in {where}"


def unchanged_folder(s, t):
    """A task in the folder itself left it as it started: on the same commit, nothing tracked changed. #1443: never
    when its work is in another worktree (a worker that made its own): the folder is unchanged, its work isn't."""
    folder = s.loc["folder"]
    if work_tree(s, t)[0] != folder:
        return False
    ok, head, _ = git(folder, "rev-parse", "HEAD")
    clean, changed, _ = git(folder, "status", "--porcelain", "--untracked-files=no")
    if not (ok and clean and not changed):
        return False
    if head == t["folder_start"]:
        return True
    # dmalis/shepherdr (Needs you only when it's yours): other tasks' merges fast-forward the folder meanwhile
    # (update_main()): unchanged when it only moved forward, on its branch, to commits its branch's upstream already has
    # (merged there by others). A move back, another branch, or a commit only it has (pushed elsewhere or not) is a change.
    ok_b, start_branch, _ = git(folder, "rev-parse", "--abbrev-ref", "HEAD")
    ok_u, upstream, _ = git(folder, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    if not (ok_b and ok_u and upstream and start_branch != "HEAD"):
        return False
    if t.get("folder_branch") and t["folder_branch"] != start_branch:
        return False
    if not git(folder, "merge-base", "--is-ancestor", t["folder_start"], "HEAD")[0]:
        return False
    mine_ok, mine, _ = git(folder, "rev-list", f"{t['folder_start']}..HEAD", "--not", upstream)
    return mine_ok and not mine.strip()


def rounds_this_run(t):
    return [r for r in t.get("reviews") or [] if r.get("result") in REVIEWED and (r.get("at") or 0) >= (t.get("started") or 0)
            and not r.get("no_commit")]  # dmalis/shepherdr#423: an artifact's round never clears its code


def carried_over(s, t, wt, reviewed, head):
    """A reviewed commit's review still holds for head: only clean merges of the base since (#741), or the same
    changes of its own against the base as a reviewed commit (#1178: a merge or rebase on a newer base that left the
    task's own diff as it was reviewed, whatever git's merge machinery made of it)."""
    return base_merges_only(s, t, wt, reviewed, head) or same_own_changes(s, t, wt, reviewed, head)


def own_diff(wt, base, commit):
    """The commit's own changes against base (from where they part): each file's header and the lines it adds and
    takes away, without line numbers or the unchanged lines around them (a newer base moves those); None when
    unknown."""
    ok, fork, _ = git(wt, "merge-base", base, commit)
    if not ok or not fork:
        return None
    ok, out, _ = git(wt, "diff", "--no-color", "--no-ext-diff", "--no-renames", "--binary", "--full-index", fork, commit)
    if not ok:
        return None
    return "\n".join(ln for ln in out.split("\n") if not ln.startswith(("index ", "@@ ", " ")) and ln != "")


def same_own_changes(s, t, wt, reviewed, head):
    """#1178: head adds and takes away exactly the lines a reviewed commit did, each against the base (here or on its
    remote): the review covers it, also after a merge whose conflicts were resolved keeping both sides. A resolution
    that changed the task's own lines or dropped the base's, or anything of its own since, differs."""
    main, base = s.loc["folder"], t.get("base") or "main"
    for b in (f"refs/remotes/{remote_of(main)}/{base}", base):
        if not git(wt, "rev-parse", "--verify", "--quiet", f"{b}^{{commit}}")[0]:
            continue
        mine = own_diff(wt, b, head)
        if not mine:
            continue   # unknown, or nothing of its own to compare (empty commits say nothing)
        for r in list(reviewed)[-10:]:
            if own_diff(wt, b, r) == mine:
                return True
    return False


def base_merges_only(s, t, wt, reviewed, head):
    """#741: everything after a reviewed commit (along the branch's first parents) is clean merges
    from its base branch (here or on its remote): each merge's other parent is in the base, and its
    tree is exactly what git's own merge of its two parents gives. Nothing of its own to review; a
    merge with conflicts, or with anything changed beyond the plain merge, still needs a round."""
    main, base = s.loc["folder"], t.get("base") or "main"
    bases = [base, f"refs/remotes/{remote_of(main)}/{base}"]
    c = head
    for _ in range(100):
        if c in reviewed:
            return c != head
        ok, line, _ = git(wt, "rev-list", "--parents", "-n", "1", c)
        parts = line.split() if ok else []
        if len(parts) != 3:
            return False  # a commit of its own (or an octopus): reviewed as usual
        _, first, other = parts
        if not any(git(wt, "merge-base", "--is-ancestor", other, b)[0] for b in bases):
            return False
        ok, tree, _ = git(wt, "merge-tree", "--write-tree", first, other)
        if not ok or not tree or tree.split()[0] != git(wt, "rev-parse", f"{c}^{{tree}}")[1]:
            return False
        c = first
    return False


def cmd_reviewed(args):
    """A task's agent records one review round of its current commit (its own review: a helper agent
    it started as its hc child, as its brief says). Uses one of its Review rounds; `ready` then accepts that
    commit. Out of rounds it is refused: ready then takes the fix unreviewed (#1557); only the person adds a round."""
    own_core_check()
    pr_body_file.take(args)   # dmalis/shepherdr#692: --pr-body-file read; a path given as --pr-body refused
    from .review_records import cmd_reviewed as from_reviewer
    if from_reviewer(args):
        return  # dmalis/shepherdr#4: Herdr starts the reviewer and records its own answer (review_records.py)
    named = [name for flag, name in (("without", "--without"), ("pr_body", "--pr-body"), ("answer", "--answer"),
                                     ("go_ahead", "--go-ahead")) if getattr(args, flag, None) is not None]
    if named:
        from .review_records import on
        with open_store(args, write=False) as s:
            herdr = on(s.find(args.id))
        if herdr and getattr(args, "proof", None):
            # Feedback 2105acf62d: the same rule that starts its reviewer (review_records.on); --proof sent it here
            raise Fail(f"Leave out --proof: {named[0]} goes with the round Herdr starts on your commit, and --proof is "
                       "for a task with no commit of its own, whose round reads its artifact (ready takes your proof as "
                       "ready --proof <id>). Nothing was changed.")
        raise Fail(f"{named[0]} is only for a task whose brief says Herdr starts its reviewer; this one records its "
                   "rounds as its brief says.")
    with open_store(args) as s:
        t = s.find(args.id)
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}).")
        on, rounds = review_limits(s, t)
        if not on:
            raise Fail(f"Review is off for {s.name(t)}: there is no round to record.")
        used = rounds_used(t)
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        head = None
        # #1443: the task's own branch wherever it is checked out, never just the folder's HEAD
        where, ref = work_tree(s, t, getattr(args, "folder", None))
        # dmalis/shepherdr#423, #464: no commit of its own (a research task): its artifact's round, never the folder's HEAD
        from .research_review import round_on, words as round_words
        art = round_on(s, t, wt, args, where)
        named = getattr(args, "commit", None)
        if art is not None:
            used = artifact_rounds(t)  # its own count: they never spend, nor clear, the rounds of a commit
        elif named:
            # The commit the round reviewed (#797), fixes perhaps committed since: one on this branch.
            ok, head, _ = git(where, "rev-parse", "--verify", "--quiet", f"{named}^{{commit}}") if where else (False, "", "")
            if not ok or not head:
                raise Fail(f"--commit {named} isn't a commit here.")
            if not git(where, "merge-base", "--is-ancestor", head, ref)[0]:
                raise Fail(f"--commit {named} isn't on this task's branch ({work_words(s, where, ref)}: its newest commit "
                           f"or before it). If its work is on another branch, point the task at it first: shepherdr-task edit "
                           f"{s.ref(t)} --branch <that branch>.")
        elif where and ref == "HEAD" and where != s.loc["folder"]:
            head = git(where, "rev-parse", "HEAD")[1]
            if git(where, "status", "--porcelain", "--untracked-files=no")[1]:
                # dmalis/shepherdr#271: still refused (fixes made while the reviewer ran: a commit made then would be
                # stamped as reviewed), but with the one command that records the commit the reviewer read
                raise Fail(f"{where} has uncommitted changes, so Herdr can't tell which commit the reviewer read. If it "
                           f"read your HEAD, {head[:7]}, record it with `{own_path()} reviewed {s.ref(t)} --folder "
                           f"{shlex.quote(s.loc['folder'])} --commit {head[:7]} --report {shlex.quote(args.report or '')}` "
                           "(your uncommitted changes aren't in it); if you committed since the review started, name the "
                           "commit it read instead.")
        elif where:
            head = git(where, "rev-parse", ref)[1] or None
        heads = {r.get("head") for r in rounds_this_run(t) if r.get("head")}
        if wt and head and head not in heads and os.path.isdir(wt) and carried_over(s, t, wt, heads, head):
            # #1178: a clean merge of the base (or the same changes on a newer base) after a reviewed commit: the review
            # holds, and no round is spent on it (agents out of rounds waited for review-more on every merge of main)
            say(args, {**view(s, t), "round": used, "rounds": rounds, "carried": True},
                f"{s.name(t)}: commit {head[:7]} only adds the base branch to a reviewed commit: its review holds, no round "
                "used. Say ready.")
            return
        if used >= rounds:
            raise Fail(f"All {rounds} review rounds of {s.name(t)} are used: that is the number the person asked for, so no "
                       "more review. Fix what the last round found at or above Must fix, commit, and say ready, writing on "
                       "the card (its details) that the last fix wasn't reviewed again.")
        from .vision import SEEN, seen_by_worker  # dmalis/shepherdr#623: the vision answers this round checked
        seen = seen_by_worker(t, getattr(args, "vision", None))
        from .review_log import report_kept  # dmalis/shepherdr#739: its lines kept, so its verdict reads as written
        text = report_kept(args.report)
        record(t, {"round": used + 1, "result": "report", "text": text, "at": now(), "head": head,
                   "by": os.environ.get("HC_TERMINAL_ID"), **(art or {}), **({SEEN: seen} if seen else {})}, s)
        t.pop("review_out", None)
        s.dirty = True
        v = view(s, t)
    on_what = round_words(art) if art is not None else f" for commit {head[:7]} ({work_words(s, where, ref)})" if head else ""
    say(args, {**v, "round": used + 1, "rounds": rounds},
        f"{s.name(t)}: review round {used + 1} of {rounds} recorded{on_what}." + newer_words(where, ref, head, rounds - used - 1))


def newer_words(where, ref, head, left):
    """dmalis/shepherdr#388: a round recorded (--commit) on a commit older than the branch's newest: what ready will then
    do with the newest, said at once rather than at ready."""
    ok, tip, _ = git(where, "rev-parse", ref) if where and head else (False, "", "")
    if not ok or not tip or tip == head:
        return ""
    then = (f"ready takes it only once a round is recorded on it ({left} left)" if left > 0 else
            "all rounds are now used, so ready takes it as it is: say in --details that the last fix wasn't reviewed again")
    return f" Your branch has a commit newer than it: {tip[:7]} (HEAD). {then}."


def add_round(s, t, labels, wait=None, why=None):
    """Adds one review round to task t once all are used, never from the task's own agent or a reviewer. -> (its rounds
    now, the notice for its worker). dmalis/shepherdr#580: answer --review-more adds it the same way (wait: the wait it
    answers). dmalis/shepherdr#617: the Assistant's own rounds only as its settings allow (overrides.plan)."""
    if labels.get("shepherdr.task") == s.key(t) or labels.get("shepherdr.role") == "reviewer":
        raise Fail("A task's own agent can't add review rounds: say why in your chat and end your turn; your Assistant decides.")
    on, rounds = review_limits(s, t)
    if not on:
        raise Fail(f"Review is off for {s.name(t)}.")
    if t["state"] == "done":
        raise Fail(f"{s.name(t)} is already done; it needs no more review.")
    used = rounds_used(t)
    if used < rounds:
        raise Fail(f"{s.name(t)} has used {used} of {rounds} review rounds; add one only when they are all used.")
    from . import overrides
    overrides.keep_grant(t, overrides.plan(s, t, labels, wait, why))
    t["review_rounds_added"] = int(t.get("review_rounds_added") or 0) + 1
    t.pop("review_out", None)
    s.dirty = True
    ht, folder = own_path(), shlex.quote(s.loc["folder"])
    note = (f"Your Assistant added one review round to {s.name(t)}: {rounds + 1} in all. Have your final commit reviewed "
            "(what changed since the last reviewed commit: does it fix that round's findings?), "
            f"record it with `{ht} reviewed {s.ref(t)} --folder {folder} --report \"<findings, a line>\"`, then run ready again.")
    from . import review_records  # dmalis/shepherdr#4: Herdr starts its reviewer
    if review_records.on(t):
        note = review_records.more_words(s, t, rounds)
    return rounds + 1, note


def cmd_review_more(args):
    """The Assistant gives a task exactly one more review round (as Shepherdr's `task review-more`), when the person
    asks for it (#1557), or on its own only as its settings allow (dmalis/shepherdr#617, overrides.plan): only once all
    its rounds are used. The limit stops an agent reviewing for ever, so the task's own agent can never raise it. Its
    agent is told."""
    labels = caller_labels()
    with open_store(args) as s:
        t = s.find(args.id)
        used = rounds_used(t)
        more, note = add_round(s, t, labels, why=getattr(args, "why", None))
        rounds = more - 1
        live = workers(s, t)
        told, held, kept, behind = None, False, False, None
        if live:
            from .news import hold, NO_AGENT, send_or_hold
            from . import answer_first  # dmalis/shepherdr#580: never ahead of the answer to the task's open wait
            behind = answer_first.hold_behind(s, t, live[-1]["address"], note)
            r = "held" if behind else send_or_hold(live[-1]["address"], note)
            if r == NO_AGENT:
                # SHEP-324: its agent exited just now: kept for the agent that restarts the task
                hold(live[-1]["address"], note, "send", task=s.key(t))
                kept = True
            told = live[-1]["address"] if r and not kept else None
            held = r == "held"
        v = view(s, t)
    # #1494: read back from the list as saved, so a round that didn't stick is said, never a silent "may now use"
    with open_store(args, write=False) as s:
        now_rounds = review_limits(s, s.find(args.id))[1]
    if now_rounds != rounds + 1:
        raise Fail(f"{s.name(t)} still has {now_rounds} review rounds after adding one (it had {rounds}): the task list "
                   f"of {s.loc['folder']} didn't keep it. Run review-more again; if it says this again, it's a Shepherdr bug.")
    # #1207: "told" only once it went; held (someone writes to that agent) is said, as when it couldn't go
    if behind == "answer":
        end = (f"; the message to {told} waits behind your answer, which its agent hasn't got yet: it goes right after "
               "it, once its turn ends.")
    elif behind:
        end = (f"; the message to {told} waits for your answer to its wait {behind}, and goes right after it: "
               f"`shepherdr-task answer {s.ref(t)} --wait {behind} \"<what to fix>\"` (or --settled to send it as it is).")
    elif kept:
        end = (f"; its agent had stopped, so nothing was typed to it: the message is kept and goes to it once "
               f"{s.name(t)} is restarted.")
    elif told and held:
        end = (f"; the message to {told} is held while its input holds unsent words: it goes once they're sent or "
               "cleared.")
    elif told:
        end = f"; told {told}."
    elif live:
        end = f"; couldn't send it to {live[-1]['address']}: tell it yourself."
    else:
        end = "; no agent is running to tell."
    say(args, {**v, "rounds": rounds + 1, "was": rounds, "used": used, "told": None if held else told, "held": told if held else None,
               **({"kept": True} if kept else {}), **({"behind": behind} if behind else {})},
        f"{s.name(t)} may now use {rounds + 1} review rounds (was {rounds}, {used} used)" + end)


def cmd_review(args):
    """A reviewer's verdict: --pass (on to merging) or --changes (back to the worker). Only for
    reviewers shepherdr-task started before task agents ran their own review: kept so they finish."""
    from .hand_in import finalize  # a later module's: imported when called
    if bool(args.passed) == bool(args.changes or args.changes_file):
        raise Fail("Say --pass, or --changes with what must be fixed.")
    text = args.changes or ""
    if args.changes_file:
        with open(args.changes_file) as f:
            text = f.read()
    with open_store(args) as s:
        t = s.find(args.id)
        from . import review_records
        if review_records.on(t) and not t.get("review"):
            # dmalis/shepherdr#4: no review of the old kind pending; its rounds are its reviewer's own records
            raise Fail(f"{s.name(t)} has no review of this kind waiting: its rounds are recorded from its reviewer's own "
                       f"log. Its agent runs `reviewed`.")
        rv = t.pop("review", None) or {}
        cfg = settings_for(s, t.get("space"))["tasks"]
        of = rv.get("of") or int(cfg.get("review_rounds") or 1)
        n = rv.get("round") or len(t.get("reviews") or []) + 1
        rec = {"round": n, "result": "pass" if args.passed else "changes", "text": (text or args.notes or "").strip(),
               "at": now(), "head": t.get("head"), "by": os.environ.get("HC_TERMINAL_ID")}
        record(t, rec, s)
        s.dirty = True
        if args.passed:
            msg = f"{s.name(t)}: review round {n} passed. " + finalize(s, t)
        else:
            last = n >= of
            if t["state"] == "ready":
                t["state"] = "running"
            sent, _ = tell(s, t, (f"Review round {n} of {of} for {s.name(t)} found what must be fixed before it can merge:\n{text.strip()}\n\n"
                                     f"Fix these, commit, then run `shepherdr-task ready {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}` again"
                                     + (" (that was the last review round)." if last else " for the next round.")), None)
            msg = f"{s.name(t)}: findings sent to {sent}."
        v = view(s, t)
    # This reviewer is finished: it ends a moment after this command returns.
    me = os.environ.get("HC_TERMINAL_ID")
    if me and rv.get("reviewer") == me:
        guard(["hc"])
        subprocess.Popen(["sh", "-c", 'sleep 4; hc kill "$1" >/dev/null 2>&1; sleep 2; hc rm "$1" >/dev/null 2>&1', "x", me],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    say(args, v, msg)
