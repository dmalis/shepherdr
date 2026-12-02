"""dmalis/shepherdr "Briefs that work as written" (#423, #464, part of "Work never stalls unseen", #438, L7): a review
round of a task with no commit of its own. A research task changes no files and commits nothing; its work is an
artifact. `reviewed` recorded its round on the folder's HEAD, a commit that had nothing to do with it (main's newest).
Now its round is recorded on the artifact its reviewer read (`reviewed --proof <id>`, else the proof it published for
this run), by id and version, and never on a commit. ready already asks no round of a task that changed nothing
(review_ledger.review_refusal); a task with commits of its own is reviewed by its commit, as before, and --proof is refused
there."""

from .base import Fail, git


def no_commit_of_its_own(s, t, wt, where=None):
    """Its work holds no change of its own: a worktree task whose branch is all in its base, or a task in the folder
    itself that left it as it started (other tasks' merges aside). Outside a git repo there is no commit to review.
    where: where review_ledger.work_tree found its work; a worktree of its worker's own (#1443) is work of its own."""
    import os
    from . import merge_gate, review_ledger
    if s.loc.get("kind") != "repo":
        return True
    if not wt and where and os.path.realpath(where) != os.path.realpath(s.loc["folder"]):
        return False
    if wt:
        dirty = git(wt, "status", "--porcelain")[1]  # its own worktree: a new file in it is its work too
        return bool(t.get("start")) and not dirty and merge_gate.in_base(s, t)
    return bool(t.get("folder_start")) and review_ledger.unchanged_folder(s, t)


def artifact(s, t, given=None):
    """{"id", "title", "version"} of the artifact given (--proof <id>), else of the proof it published since it started,
    else of the newest artifact it published since; None when it has none."""
    from .proof import artifact_anywhere, artifacts_of, find_proof, task_artifacts
    got = find_proof(s, t, given) or (None if given else next(iter(task_artifacts(s, t)), None))  # refuses an unknown id
    if not got:
        return None
    a = next((a for a in artifacts_of(s.loc["folder"]) if a.get("id") == got["id"]), None) or artifact_anywhere(got["id"]) or {}
    return {"id": got["id"], "title": got["title"], **({"version": a["version"]} if a.get("version") else {})}


def round_on(s, t, wt, args, where=None):
    """None: the round is a commit's, as before. Else what it is recorded on instead: {"artifact": {...}}, or {} when
    the task has no commit of its own and no artifact yet."""
    given = getattr(args, "proof", None)
    if not no_commit_of_its_own(s, t, wt, where):
        if given:
            raise Fail(f"{s.name(t)} has changes of its own: its review is of its commit. Leave out --proof (and commit "
                       "first if they aren't committed).")
        return None
    if getattr(args, "commit", None) and not given:
        return None  # a commit named on purpose: as before
    got = artifact(s, t, given)
    return {"no_commit": True, **({"artifact": got} if got else {})}


def words(on):
    """What reviewed says it recorded the round on."""
    a = on.get("artifact")
    if a:
        return f" for its artifact {a['title']} ({a['id']}" + (f", v{a['version']}" if a.get("version") else "") + ")"
    return (" for this task's work: it has no commit of its own and no artifact yet (name the one your reviewer read "
            "with --proof <its id>)")
