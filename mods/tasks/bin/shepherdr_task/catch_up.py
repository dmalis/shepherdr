"""dmalis/shepherdr "Reviewer catch-up wording" (#475, part of #438): the brief's words for a task with review on.

The brief said to review, then fetch and rebase before ready, so the commit the reviewer read and the one shipped
differed (finding 2380c01641). Now a worktree task catches up with its base before its first round, and is told what
ready does when the base moves again: today's rules, as `review_ledger.review_refusal` and `carried_over` apply them (a
clean merge of the base onto a reviewed commit, or its own changes exactly as reviewed, keeps the round; changed own
changes need a new round while rounds are left; once they are used, ready takes the final commit unreviewed). The
sync's gate (`tools/sync/gate.py review_round`) still wants a round on its exact head: unchanged, and not said here.

Every worker waits on its own reviewer with `shepherdr-task wait-for` (#215): `hc wait` alone can end at its startup,
turn 0. Upstream's worker template still says `hc wait`; the brief's own words win over it. Words only: nothing here
acts on work.
"""


def review_words(ht, base, rounds, worktree):
    """What the brief adds after its review sentence: the catch-up (worktree tasks only) and the wait."""
    text = ""
    if worktree:
        text += (f" Catch up before you review, too: fetch and rebase onto {base}'s newest (as above) before your first "
                 f"review round, so your reviewer reads what you will ship, and record the round on that commit. If {base} "
                 f"moves again before ready, catch up once more. Ready also takes a commit no round was recorded on when "
                 f"a reviewed commit's round carries over to it: a clean merge of {base} onto a reviewed commit, or your own "
                 f"changes against {base} left exactly as they were reviewed (a rebase, or a conflict resolution that kept "
                 f"them as they were), keeps the round. Own changes that differ from the reviewed ones (a resolution that "
                 f"changed them, anything new) need a new round while rounds are left; once all {rounds} are used, ready "
                 f"takes your final commit unreviewed: say so in ready's --details.")
    from .wait_words import wait_line  # #584: the one wait, in the same words everywhere
    text += (f" Wait on your reviewer with {wait_line('<its name>', ht)}, not a bare `hc wait`: that "
             "can end while it is still starting (turn 0).")
    return text


def research_words(ht, ref, folder, herdr_starts=False):
    """dmalis/shepherdr "Briefs that work as written" (#423, #464): a task that commits nothing (a research task) has its
    artifact reviewed, and its round recorded on it (research_review.py), never on a commit. herdr_starts: its brief says
    Herdr starts its reviewer, which needs a commit: for an artifact the worker starts it (Checks preflight before start:
    a research task asked twice how, then handed in without a round)."""
    who = (" Herdr starts reviewers only on a commit, so for an artifact you start yours yourself, as the Review rule "
           "says (`hc run --bg` with `--label shepherdr.role=reviewer`), read-only:" if herdr_starts else "")
    return (f" No commit of your own (a research task, its work an artifact):{who} give your reviewer the artifact's "
            f"files at its newest version (`shepherdr-artifact show <its id>` says where they are) in place of a diff, and "
            f"record the round with `{ht} reviewed {ref} --folder {folder} --proof <its id> --report \"<its findings in a "
            "line>\"`: it is recorded on that artifact's version, pinned, never on a commit.")
