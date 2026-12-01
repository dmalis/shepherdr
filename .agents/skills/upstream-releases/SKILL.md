---
name: upstream-releases
description: Read each new upstream Shepherdr release and file what is worth taking here as an issue of ours. Use for the "Read upstream releases" schedule's runs, or when asked what upstream's latest release brings.
---

# Reading upstream's releases

This fork is its own product (FORK.md: "The aim"). Nothing of upstream's merges in: upstream's releases are a source
of ideas and fixes, read once each, and what is worth having becomes an issue of ours, built here like any other
(fork-patch skill). Run it from this space's folder; it changes no file in the repo.

## 1. What to read

1. `fork/bin/release-check` (the schedule ran it already; its lines are in your brief). Exit 1: **nothing new**, go to
   step 4.
2. The record of the last release read is `.private/upstream-releases.json`, `{"read": "vX.Y.Z"}`. No record yet: the
   starting point is the newest release main holds, `git describe --tags --match 'v*' --abbrev=0 origin/main`
   (after `git fetch -q origin`).
3. `git fetch -q upstream --tags`. The releases to read are the stable `vX.Y.Z` tags after the starting point, oldest
   first.

## 2. Read each release

For each release, its notes (`gh release view <tag> -R eliasstravik/shepherdr --json name,body,publishedAt`) and its
`CHANGELOG.md` lines (`git show <tag>:CHANGELOG.md`). Weigh every item, in this order:
1. **Fixes for a new Claude Code or Codex version** (a changed screen, flag, hook, model list or session log). These
   come first: our agents run the same CLIs, so the break is likely ours too. Check whether ours breaks the same way
   (the files upstream's commit touched, `git show <its sha> --stat`, against ours).
2. **Other bug fixes** that our code shares: the same file or function still does what upstream fixed.
3. **Features and changes** that fit VISION.md and the person's open issues.

An item is **worth taking** when our Shepherdr has the same problem, or the feature serves VISION.md, and we don't
already do it. Before filing, check our own record: `git log origin/main --oneline -i --grep <word>`, and
`shepherdr-task triage gate --folder <this space> --title "<line>" --details "<what upstream changed>"` (read only).
Anything but "new" files nothing: a task already on it gets the news (`shepherdr-task reply`), an open issue gets the
upstream release as a comment. Everything else is **left**: note it for the report, in a few words with why.

## 3. File what is worth taking

One issue per item, on dmalis/shepherdr, written to a file in your scratch folder and passed through
`fork/bin/sync public-check <file>` first:
- **Title:** what changes for the person, in our words.
- **Body:** "Why:" (what goes wrong here, or what the person gains), "What upstream did:" (in a few lines, with
  "upstream release vX.Y.Z" and the commit's short SHA as plain text: no `#`, no link), "What it does here:" and
  "Acceptance criteria:". How we build it is the task's choice: upstream's commit (`git cherry-pick -x`) when it
  applies cleanly to ours, else written in our shape.
- **Labels:** its kind (`bug` or `enhancement`), `patch`, and `needs-triage`. Triage scores it.
- **Milestone** (FORK.md: "Work moves by milestone"): a fix for a new Claude Code or Codex version that breaks our
  agents stops work, so it joins the open milestone with the lowest number; the rest join the last open milestone.

Then `fork/bin/found`: it hands each new issue to this space's Assistant once (FORK.md: "Every post becomes work here,
once").

## 4. Record and report

1. After every release was read and its issues filed, write the newest release read to
   `.private/upstream-releases.json`, `{"read": "vX.Y.Z"}`. A run that stopped part way writes the last release it
   finished, so the next run starts after it.
2. End the run with `shepherdr-task ready <this run's key> --folder <this space>` and one of:
   - `--nothing`: no new release, or nothing in it worth taking and nothing left to tell.
   - `--told "<words>"`: for the person, who doesn't code: each release read, the issues filed by what they are with
     their link after ("Codex 0.9's new sign-in screen (#850)"), and in one line what was left and why.
